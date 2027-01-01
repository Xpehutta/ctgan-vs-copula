| method | runs/planned | KS median [Q1-Q3] | KS 95% CI (cluster) | web drift median | gate pass | raw viol. (median) | exact vs train |
|---|---|---|---|---|---|---|---|
| empirical_quantile | 15/15 | 0.0475 [0.0400-0.0644] | [0.0400-0.0613] | +0.117 | 40% | 0.0 | 0.370 |
| strict_gaussian_copula | 15/15 | 0.0375 [0.0300-0.0444] | [0.0325-0.0413] | +0.325 | 0% | 0.0 | 0.384 |
| parametric_lognormal | 15/15 | 0.0413 [0.0338-0.0507] | [0.0400-0.0500] | +0.029 | 40% | 0.0 | 0.169 |
| sdv_gaussian_copula | 15/15 | 0.1338 [0.1281-0.1381] | [0.1325-0.1338] | +0.275 | 0% | 188.0 | 0.128 |
| stratified_bootstrap | 15/15 | 0.0450 [0.0419-0.0519] | [0.0425-0.0513] | +0.016 | 33% | 0.0 | 1.000 |
| true_law_sample | 15/15 | 0.0338 [0.0312-0.0426] | [0.0325-0.0350] | +0.004 | 67% | 0.0 | 0.163 |
| ctgan:base-300 | 15/15 | 0.1813 [0.1719-0.2025] | [0.1763-0.1887] | +0.452 | 0% | 122.0 | 0.115 |
| ctgan:log | 15/15 | 0.2037 [0.1438-0.2400] | [0.1388-0.2363] | +1.680 | 0% | 132.0 | 0.134 |
| ctgan:log+bs200 | 15/15 | 0.1663 [0.1531-0.2006] | [0.1525-0.1713] | +1.012 | 0% | 127.0 | 0.136 |
| ctgan:log+bs200+pac5 | 15/15 | 0.1500 [0.1350-0.1638] | [0.1275-0.1512] | +0.747 | 0% | 105.0 | 0.140 |

Note: Cluster bootstrap resamples the 3 dataset(s) only: 27 ordered bootstrap draws and 10 multiplicity pattern(s). These intervals are exploratory — do not claim statistical superiority from them; prefer adding independent datasets over adding method seeds.

Paired differences (median over identical dataset x seed cells), vs empirical_quantile:

| row | cells | median KS diff | KS diff 95% CI | median abs-max-drift diff |
|---|---|---|---|---|
| strict_gaussian_copula | 15 | -0.0150 | [-0.0200-+0.0050] | +0.142 |
| parametric_lognormal | 15 | -0.0087 | [-0.0162--0.0062] | -0.030 |
| sdv_gaussian_copula | 15 | +0.0862 | [+0.0775-+0.0951] | +3.097 |
| stratified_bootstrap | 15 | -0.0075 | [-0.0175-+0.0187] | -0.001 |
| true_law_sample | 15 | -0.0175 | [-0.0275--0.0050] | -0.034 |
| ctgan:base-300 | 15 | +0.1274 | [+0.1213-+0.1288] | +0.383 |
| ctgan:log | 15 | +0.1562 | [+0.1188-+0.1763] | +1.498 |
| ctgan:log+bs200 | 15 | +0.1238 | [+0.0988-+0.1325] | +0.803 |
| ctgan:log+bs200+pac5 | 15 | +0.1025 | [+0.0662-+0.1038] | +0.565 |

Verification: {"all_rows_complete": true, "cells_recorded": 150, "complete_cells": true, "duplicate_checksum_groups": 0, "expected_cells": 150, "gate_mismatches": [], "historical_failures": 0, "invalid_runs": [], "missing_cells": [], "paired_all_complete": true, "paired_cells": {"ctgan:base-300": 15, "ctgan:log": 15, "ctgan:log+bs200": 15, "ctgan:log+bs200+pac5": 15, "parametric_lognormal": 15, "sdv_gaussian_copula": 15, "stratified_bootstrap": 15, "strict_gaussian_copula": 15, "true_law_sample": 15}, "planned_per_row": 15, "post_violations_total": 0, "raw_violation_runs": 75, "unexpected_cells": [], "unique_cells": true, "unresolved_failures": 0}
