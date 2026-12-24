"""The six Stage 1 candidates (spec 4.3). All minimise squared error."""

from __future__ import annotations

from catboost import CatBoostRegressor
from lightgbm import LGBMRegressor
from sklearn.compose import ColumnTransformer, TransformedTargetRegressor
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.neural_network import MLPRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from xgboost import XGBRegressor

from src.features.stage1_features import CATEGORICAL, NUMERIC

NAMES = ["linear_regression", "random_forest", "lightgbm", "xgboost", "catboost", "mlp"]


def _pipeline(regressor, scale_numeric: bool = False) -> Pipeline:
    encode = ColumnTransformer([
        ("categories", OneHotEncoder(handle_unknown="ignore", sparse_output=False), CATEGORICAL),
        ("numbers", StandardScaler() if scale_numeric else "passthrough", NUMERIC),
    ])
    return Pipeline([("encode", encode), ("model", regressor)])


def make_model(name: str, params: dict, seed: int):
    """Unfitted model with fit(X, y) / predict(X) on a FEATURES DataFrame."""
    params = dict(params)
    if name == "linear_regression":
        return _pipeline(LinearRegression(**params))
    if name == "random_forest":
        return _pipeline(RandomForestRegressor(random_state=seed, n_jobs=-1, **params))
    if name == "lightgbm":
        return _pipeline(LGBMRegressor(objective="regression", random_state=seed, n_jobs=1,
                                       verbose=-1, **params))
    if name == "xgboost":
        return _pipeline(XGBRegressor(objective="reg:squarederror", random_state=seed,
                                      n_jobs=1, **params))
    if name == "catboost":   # handles the categorical columns itself
        return CatBoostRegressor(loss_function="RMSE", cat_features=CATEGORICAL,
                                 random_seed=seed, verbose=0, thread_count=1,
                                 allow_writing_files=False, **params)
    if name == "mlp":        # experimental
        if "hidden_layer_sizes" in params:
            params["hidden_layer_sizes"] = tuple(params["hidden_layer_sizes"])
        network = MLPRegressor(random_state=seed, max_iter=500, early_stopping=True,
                               n_iter_no_change=15, **params)
        return TransformedTargetRegressor(_pipeline(network, scale_numeric=True),
                                          transformer=StandardScaler())
    raise ValueError(f"unknown model {name!r}")
