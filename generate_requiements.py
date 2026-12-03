import os
from importlib.metadata import version, PackageNotFoundError

# Packages each service needs (pip names)
BACKEND = [
    "fastapi", "uvicorn", "mysql-connector-python", "pydantic",
    "numpy", "pandas", "joblib",
    "scikit-learn", "xgboost",      # needed to load foodwise_model.joblib
]
FRONTEND = ["streamlit", "requests", "pandas"]


def write_requirements(folder, packages):
    os.makedirs(folder, exist_ok=True)
    lines, missing = [], []
    for pkg in packages:
        try:
            lines.append(f"{pkg}=={version(pkg)}")
        except PackageNotFoundError:
            missing.append(pkg)
    path = os.path.join(folder, "requirements.txt")
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Wrote {path}")
    for line in lines:
        print("   ", line)
    if missing:
        print("   NOT INSTALLED here (install them, then run again):", ", ".join(missing))


write_requirements("backend", BACKEND)
write_requirements("frontend", FRONTEND)

import sys
print(f"\nPython version used: {sys.version.split()[0]}  (give this to the person deploying)")