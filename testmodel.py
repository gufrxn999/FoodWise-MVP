import streamlit as st, joblib, numpy as np, pandas as pd

MODEL_PATH = r"D:\FoodWise-MVP\model\foodwise_model.joblib"
CSV_PATH   = r"D:\FoodWise-MVP\synthetic_data\foodwise_synthetic_data.csv"        # change if your file is elsewhere

st.set_page_config(page_title="FoodWise demo", page_icon="🍃")

@st.cache_resource
def load_model():
    return joblib.load(MODEL_PATH)

@st.cache_data
def load_data():
    df = pd.read_csv(CSV_PATH, parse_dates=["date"])
    df["item"] = df["item"].replace({"Veg Biryani": "Veg biriyani",
                                     "Chapati": "Fresh chapati",
                                     "Dal Makhani": "Dal makhani"})
    return df.sort_values(["item", "date"]).reset_index(drop=True)

saved = load_model()
df = load_data()

def predict_next_day(item, weekday, is_holiday, last7, buffer):
    roll = np.mean(last7)
    row = {"item": item, "weekday": weekday, "is_holiday_num": int(is_holiday)}
    for k in range(1, 8):
        row[f"rel_lag_{k}"] = last7[-k] / roll
    demand = float(saved["model"].predict(pd.DataFrame([row])[saved["features"]])[0] * roll)
    cook = demand * (1 + buffer)
    if item == "Fresh chapati":
        return round(demand), int(np.ceil(cook)), "count"
    return round(demand, 1), round(cook, 1), "kg"

# ---------------- Page ----------------
st.title("🍃 FoodWise: next-day planning hint")
st.caption("ML model predicts demand from the last 7 days, the weekday and the holiday flag.")

item   = st.selectbox("Food item", sorted(df.item.unique()))
mode   = st.radio("Where should the last 7 days come from?",
                  ["Real history from the dataset", "I will type them in"], horizontal=True)
buffer = st.slider("Safety buffer (%)", 0, 25, int(round(saved["buffer"] * 100))) / 100
d_item = df[df.item == item].reset_index(drop=True)

if mode == "Real history from the dataset":
    day = st.date_input("Day to plan for",
                        value=d_item.date.max().date(),
                        min_value=d_item.date.min().date() + pd.Timedelta(days=7),
                        max_value=d_item.date.max().date())
    day = pd.Timestamp(day)
    last7 = d_item[d_item.date < day].demand.tail(7).tolist()
    actual_row = d_item[d_item.date == day].iloc[0]
    is_holiday = actual_row.is_holiday == "yes"
    st.write(f"**{day.strftime('%A')}**, holiday: **{'yes' if is_holiday else 'no'}**")
else:
    day = pd.Timestamp(st.date_input("Day to plan for"))
    is_weekend = day.dayofweek >= 5
    is_holiday = True if is_weekend else st.checkbox("Public holiday / festival today?")
    st.write(f"**{day.strftime('%A')}**, holiday: **{'yes' if is_holiday else 'no'}**" +
            (" (weekends are always holidays)" if is_weekend else ""))
    st.write("Demand of the last 7 days (oldest to newest):")
    defaults = d_item.demand.tail(7).tolist()
    cols = st.columns(7)
    last7 = [c.number_input(f"Day -{7 - i}", value=float(defaults[i]), key=f"{item}_{i}")
            for i, c in enumerate(cols)]
    actual_row = None

if st.button("Predict", type="primary"):
    demand, cook, unit = predict_next_day(item, day.strftime("%A"), is_holiday, last7, buffer)
    c1, c2, c3 = st.columns(3)
    c1.metric("Predicted demand", f"{demand} {unit}")
    c2.metric("Cook this much", f"{cook} {unit}")
    c3.metric("Expected waste", f"{round(cook - demand, 1)} {unit}")

    chart = pd.DataFrame({"demand": list(last7) + [demand]},
                        index=[f"Day -{7 - i}" for i in range(7)] + ["Predicted"])
    st.bar_chart(chart)

    if actual_row is not None:
        err = abs(demand - actual_row.demand) / actual_row.demand * 100
        st.info(f"Actual demand that day: {actual_row.demand} {unit}  |  model error: {err:.1f}%")