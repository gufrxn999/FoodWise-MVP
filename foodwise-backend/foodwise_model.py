"""
FoodWise - next-day food demand forecasting.

Converted from the Foodwise_model.ipynb notebook so it can be imported by a
backend service or run from the command line.

Method (same as the notebook)
-----------------------------
* Features: item, weekday, is_holiday and the last 7 days of demand expressed
  as ratios of their own 7-day mean (so one model works for items with very
  different scales, e.g. chapati counts vs. dal kg).
* Target: demand / 7-day mean ("ratio"); multiplied back by the mean to get
  the real demand.
* Candidates: Ridge, Lasso, RandomForest, XGBoost, tuned with
  TimeSeriesSplit. Models within 2% of the best validation MAE are tied and
  the one with the smallest train/validation gap wins.
* A safety buffer (default: 90th percentile of validation under-prediction)
  is added on top of predicted demand to get the production quantity.

Command line
------------
    # train and save the model
    python foodwise_model.py train --data data/foodwise_synthetic_data.csv \
        --model-path foodwise_model.joblib

    # predict tomorrow's demand for one item
    python foodwise_model.py predict --item "Dal makhani" --weekday Wednesday \
        --last7 38 36 40 44 52 50 37

Backend usage
-------------
    from foodwise_model import FoodwisePredictor

    predictor = FoodwisePredictor.load("foodwise_model.joblib")   # load once at startup
    result = predictor.predict_next_day(
        item="Dal makhani",
        weekday="Wednesday",
        is_holiday=False,
        last7=[38, 36, 40, 44, 52, 50, 37],   # oldest first, newest last
    )
    # {'demand': 37.0, 'cook': 41.2, 'expected_waste': 4.2, 'unit': 'kg'}
"""

from __future__ import annotations

import argparse
import json
import logging
import warnings
from pathlib import Path
from typing import Sequence

import joblib
import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import Lasso, LinearRegression, Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import GridSearchCV, TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from xgboost import XGBRegressor

warnings.filterwarnings("ignore")
logger = logging.getLogger("foodwise")

# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
N_LAGS = 7
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

# Raw names in the dataset -> standard names used by the model
ITEM_ALIASES = {
    "Veg Biryani": "Veg biriyani",
    "Chapati": "Fresh chapati",
    "Dal Makhani": "Dal makhani",
}
COUNT_ITEMS = {"Fresh chapati"}  # sold as whole pieces (count); everything else is kg

CAT_COLS = ["item", "weekday"]
NUM_COLS = ["is_holiday_num"] + [f"rel_lag_{k}" for k in range(1, N_LAGS + 1)]
FEATURES = CAT_COLS + NUM_COLS

# Time-based split dates (same as the notebook)
VAL_START = "2026-09-01"
TEST_START = "2026-10-16"

DEFAULT_BUFFER_QUANTILE = 0.90
DEFAULT_MODEL_PATH = "foodwise_model.joblib"
RANDOM_STATE = 42


# --------------------------------------------------------------------------- #
# Data preparation
# --------------------------------------------------------------------------- #
def normalize_item(item: str) -> str:
    """Map raw item names (e.g. 'Veg Biryani') to the standard model names."""
    return ITEM_ALIASES.get(item, ITEM_ALIASES.get(item.title(), item))


def load_data(path: str | Path) -> pd.DataFrame:
    """Load the raw CSV and standardise item names."""
    df = pd.read_csv(path, parse_dates=["date"])
    required = {"date", "item", "weekday", "is_holiday", "demand"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Data is missing required columns: {sorted(missing)}")
    df["item"] = df["item"].replace(ITEM_ALIASES)
    df = df.sort_values(["item", "date"]).reset_index(drop=True)  # sorted so lags are correct
    return df


def build_features(df: pd.DataFrame) -> pd.DataFrame:
    """Create lag, rolling-mean, ratio features and the ratio target."""
    df = df.sort_values(["item", "date"]).reset_index(drop=True).copy()

    grouped = df.groupby("item")["demand"]
    for k in range(1, N_LAGS + 1):
        df[f"lag_{k}"] = grouped.shift(k)  # lag_1 = yesterday ... lag_7 = same weekday last week
    df["roll_mean_7"] = df[[f"lag_{k}" for k in range(1, N_LAGS + 1)]].mean(axis=1)

    # first 7 days of each item have no full history
    df = df.dropna(subset=[f"lag_{k}" for k in range(1, N_LAGS + 1)]).reset_index(drop=True)
    df = df.sort_values(["date", "item"]).reset_index(drop=True)  # by DATE, needed for time-based CV

    for k in range(1, N_LAGS + 1):
        df[f"rel_lag_{k}"] = df[f"lag_{k}"] / df["roll_mean_7"]
    df["ratio"] = df["demand"] / df["roll_mean_7"]  # TARGET
    df["is_holiday_num"] = (df["is_holiday"].astype(str).str.lower() == "yes").astype(int)
    return df


def time_split(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Chronological train / validation / test split."""
    train = df[df["date"] < VAL_START]
    val = df[(df["date"] >= VAL_START) & (df["date"] < TEST_START)]
    test = df[df["date"] >= TEST_START]
    if min(len(train), len(val), len(test)) == 0:
        raise ValueError(
            f"Empty split (train={len(train)}, val={len(val)}, test={len(test)}). "
            f"Data must cover dates around {VAL_START} and {TEST_START}; "
            "adjust VAL_START / TEST_START for your data."
        )
    return train, val, test


# --------------------------------------------------------------------------- #
# Metrics
# --------------------------------------------------------------------------- #
def scores(part: pd.DataFrame, pred_ratio: np.ndarray) -> dict:
    """Metrics on the real demand scale (ratio prediction x 7-day mean)."""
    pred = np.asarray(pred_ratio) * part["roll_mean_7"].values
    y = part["demand"].values
    return {
        "MAE": mean_absolute_error(y, pred),
        "RMSE": mean_squared_error(y, pred) ** 0.5,
        "MAPE": float(np.mean(np.abs(y - pred) / y) * 100),
        "R2": r2_score(y, pred),
    }


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #
def make_models() -> dict[str, Pipeline]:
    prep_linear = ColumnTransformer([
        ("cat", OneHotEncoder(handle_unknown="ignore"), CAT_COLS),
        ("num", StandardScaler(), NUM_COLS),
    ])
    prep_tree = ColumnTransformer(
        [("cat", OneHotEncoder(handle_unknown="ignore"), CAT_COLS)],
        remainder="passthrough",
    )
    return {
        "Ridge": Pipeline([("prep", prep_linear), ("m", Ridge(alpha=1.0))]),
        "Lasso": Pipeline([("prep", prep_linear), ("m", Lasso(alpha=0.001))]),
        "RandomForest": Pipeline([
            ("prep", prep_tree),
            ("m", RandomForestRegressor(n_estimators=300, random_state=RANDOM_STATE)),
        ]),
        "XGBoost": Pipeline([
            ("prep", prep_tree),
            ("m", XGBRegressor(n_estimators=300, random_state=RANDOM_STATE, verbosity=0)),
        ]),
    }


PARAM_GRIDS = {
    "Ridge": {"m__alpha": [0.01, 0.1, 1, 10, 100]},
    "Lasso": {"m__alpha": [0.0001, 0.001, 0.01, 0.1]},
    "RandomForest": {
        "m__n_estimators": [200, 400],
        "m__max_depth": [3, 5, 8],
        "m__min_samples_leaf": [5, 10, 20],
    },
    "XGBoost": {
        "m__n_estimators": [100, 300],
        "m__max_depth": [2, 3, 4],
        "m__learning_rate": [0.03, 0.1],
        "m__subsample": [0.8],
        "m__min_child_weight": [3, 10],
    },
}


def tune_models(train: pd.DataFrame, val: pd.DataFrame) -> tuple[dict, pd.DataFrame]:
    """Grid-search every model with TimeSeriesSplit (never trains on the future)."""
    models = make_models()
    cv = TimeSeriesSplit(n_splits=4)
    tuned, rows = {}, []
    for name, grid in PARAM_GRIDS.items():
        logger.info("Tuning %s ...", name)
        gs = GridSearchCV(models[name], grid, cv=cv, scoring="neg_mean_absolute_error", n_jobs=-1)
        gs.fit(train[FEATURES], train["ratio"])
        tuned[name] = gs.best_estimator_
        tr = scores(train, gs.predict(train[FEATURES]))
        va = scores(val, gs.predict(val[FEATURES]))
        rows.append({
            "model": name, "best_params": gs.best_params_,
            "train_MAE": tr["MAE"], "val_MAE": va["MAE"], "gap": va["MAE"] / tr["MAE"],
            "val_RMSE": va["RMSE"], "val_MAPE": va["MAPE"], "val_R2": va["R2"],
        })
    return tuned, pd.DataFrame(rows)


def select_best(results: pd.DataFrame) -> str:
    """Models within 2% of the best validation MAE are tied; pick the smallest train/val gap."""
    best_val = results["val_MAE"].min()
    close = results[results["val_MAE"] <= best_val * 1.02]
    return close.sort_values("gap").iloc[0]["model"]


def compute_buffer(model: Pipeline, val: pd.DataFrame, quantile: float) -> float:
    """Safety buffer from validation under-prediction (>1 means demand was under-predicted)."""
    val_pred = model.predict(val[FEATURES]) * val["roll_mean_7"].values
    miss = val["demand"].values / val_pred
    return float(np.quantile(miss, quantile) - 1)


# --------------------------------------------------------------------------- #
# Training entry point
# --------------------------------------------------------------------------- #
def train_and_save(
    data_path: str | Path,
    model_path: str | Path = DEFAULT_MODEL_PATH,
    buffer_quantile: float = DEFAULT_BUFFER_QUANTILE,
) -> dict:
    """Full pipeline: load -> features -> tune -> select -> evaluate -> refit on all data -> save."""
    df = build_features(load_data(data_path))
    train, val, test = time_split(df)
    logger.info("Rows: train=%d val=%d test=%d", len(train), len(val), len(test))

    tuned, results = tune_models(train, val)
    best_name = select_best(results)
    logger.info("Chosen model: %s", best_name)

    # Buffer from the tuned model trained on train only (as in the notebook)
    buffer = compute_buffer(tuned[best_name], val, buffer_quantile)

    # One-time honest test evaluation: refit on train + val
    trainval = pd.concat([train, val])
    final = clone(tuned[best_name]).fit(trainval[FEATURES], trainval["ratio"])
    test_ratio = final.predict(test[FEATURES])
    test_scores = scores(test, test_ratio)
    baseline = scores(test, (test["lag_7"] / test["roll_mean_7"]).values)

    test_pred = test_ratio * test["roll_mean_7"].values
    prod = test_pred * (1 + buffer)
    risk = {
        "days_short_pct": float((prod < test["demand"].values).mean() * 100),
        "waste_share_pct": float(((prod - test["demand"].values).clip(0).sum() / prod.sum()) * 100),
    }

    # Deployment model: refit on ALL data
    deploy_model = clone(tuned[best_name]).fit(df[FEATURES], df["ratio"])
    artifact = {"model": deploy_model, "features": FEATURES, "buffer": buffer, "model_name": best_name}
    model_path = Path(model_path)
    model_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(artifact, model_path)
    logger.info("Saved model to %s", model_path)

    report = {
        "chosen_model": best_name,
        "buffer_pct": round(buffer * 100, 1),
        "buffer_quantile": buffer_quantile,
        "test_metrics": {k: round(float(v), 3) for k, v in test_scores.items()},
        "baseline_lag7_test_metrics": {k: round(float(v), 3) for k, v in baseline.items()},
        "test_risk_with_buffer": {k: round(v, 1) for k, v in risk.items()},
        "validation_results": results.drop(columns="best_params").round(3).to_dict("records"),
    }
    return report


# --------------------------------------------------------------------------- #
# Inference (use this in the backend)
# --------------------------------------------------------------------------- #
class FoodwisePredictor:
    """Loads the saved model once and serves predictions. Safe to reuse across requests."""

    def __init__(self, artifact: dict):
        self.model = artifact["model"]
        self.features = artifact["features"]
        self.buffer = float(artifact["buffer"])
        self.model_name = artifact.get("model_name", "unknown")

    @classmethod
    def load(cls, model_path: str | Path = DEFAULT_MODEL_PATH) -> "FoodwisePredictor":
        path = Path(model_path)
        if not path.exists():
            raise FileNotFoundError(f"Model file not found: {path}. Run `train` first.")
        return cls(joblib.load(path))

    def predict_next_day(
        self,
        item: str,
        weekday: str,
        is_holiday: bool,
        last7: Sequence[float],
    ) -> dict:
        """
        Predict tomorrow's demand and how much to cook.

        Args:
            item: e.g. "Dal makhani", "Fresh chapati", "Veg biriyani".
            weekday: weekday of the day being predicted, e.g. "Wednesday".
            is_holiday: whether the day being predicted is a holiday.
            last7: demand of the previous 7 days, oldest first, newest last.
        """
        item = normalize_item(item)
        weekday = str(weekday).strip().capitalize()
        if weekday not in WEEKDAYS:
            raise ValueError(f"weekday must be one of {WEEKDAYS}, got {weekday!r}")
        last7 = [float(x) for x in last7]
        if len(last7) != N_LAGS:
            raise ValueError(f"last7 must contain exactly {N_LAGS} values, got {len(last7)}")
        if any(x < 0 for x in last7):
            raise ValueError("last7 values must be non-negative")
        roll = float(np.mean(last7))
        if roll <= 0:
            raise ValueError("last7 must not be all zeros")

        row = {"item": item, "weekday": weekday, "is_holiday_num": int(bool(is_holiday))}
        for k in range(1, N_LAGS + 1):
            row[f"rel_lag_{k}"] = last7[-k] / roll  # lag_1 = last element

        demand = float(self.model.predict(pd.DataFrame([row])[self.features])[0]) * roll
        production = demand * (1 + self.buffer)

        if item in COUNT_ITEMS:  # whole pieces: round production up
            demand_i, prod_i = int(round(demand)), int(np.ceil(production))
            return {"demand": demand_i, "cook": prod_i,
                    "expected_waste": prod_i - demand_i, "unit": "count"}
        return {"demand": round(demand, 1), "cook": round(production, 1),
                "expected_waste": round(production - demand, 1), "unit": "kg"}


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="FoodWise demand forecasting")
    sub = p.add_subparsers(dest="command", required=True)

    t = sub.add_parser("train", help="Train the model and save it")
    t.add_argument("--data", required=True, help="Path to foodwise CSV")
    t.add_argument("--model-path", default=DEFAULT_MODEL_PATH)
    t.add_argument("--buffer-quantile", type=float, default=DEFAULT_BUFFER_QUANTILE,
                   help="Share of days the buffer should cover (0.70-0.95). Default 0.90")

    q = sub.add_parser("predict", help="Predict next-day demand for one item")
    q.add_argument("--model-path", default=DEFAULT_MODEL_PATH)
    q.add_argument("--item", required=True)
    q.add_argument("--weekday", required=True)
    q.add_argument("--holiday", action="store_true", help="Day being predicted is a holiday")
    q.add_argument("--last7", required=True, nargs=N_LAGS, type=float,
                   help="Last 7 days of demand, oldest first")
    return p.parse_args()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    args = _parse_args()
    if args.command == "train":
        report = train_and_save(args.data, args.model_path, args.buffer_quantile)
        print(json.dumps(report, indent=2))
    else:
        predictor = FoodwisePredictor.load(args.model_path)
        result = predictor.predict_next_day(args.item, args.weekday, args.holiday, args.last7)
        print(json.dumps(result))


if __name__ == "__main__":
    main()
