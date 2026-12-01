import numpy as np
import pandas as pd
import pytest

from repair_b3_features import repair


def test_repair_only_corrects_confirmed_spread_scale(tmp_path):
    reference = pd.DataFrame({
        "midprice_returns": [0.0, 0.1],
        "spread_normalized": [0.5, 0.25],
        "order_book_imbalance": [-1.0, 1.0],
        "trade_intensity": [1, 2],
    })
    current = reference.copy()
    current["spread_normalized"] *= 4
    ref_path, cur_path, out_path = (tmp_path / name for name in ("ref.csv", "cur.csv", "out.csv"))
    reference.to_csv(ref_path, index=False)
    current.to_csv(cur_path, index=False)

    repair(str(ref_path), str(cur_path), str(out_path))
    assert np.allclose(pd.read_csv(out_path), reference)

    for input_path in (ref_path, cur_path):
        with pytest.raises(SystemExit, match="overwrite an input"):
            repair(str(ref_path), str(cur_path), str(input_path))

    reference.loc[0, "spread_normalized"] = 0
    reference.to_csv(ref_path, index=False)
    with pytest.raises(SystemExit, match="reference is zero"):
        repair(str(ref_path), str(cur_path), str(out_path))
