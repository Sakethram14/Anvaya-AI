| Index | Adopted | Parameter | Before: plan | Before ms | After: plan | After ms | Buffers before → after |
|---|---|---|---|---:|---|---:|---|
| `bk_lookup` | yes | common | Parallel Seq Scan | 28.42 | Index Only Scan | 0.017 | 15468 → 5 |
| `bk_lookup` | yes | rare | Parallel Seq Scan | 27.42 | Index Only Scan | 0.006 | 15468 → 4 |
| `nr_name_trgm` | yes | common | Parallel Seq Scan | 82.19 | Bitmap Heap Scan, Bitmap Index Scan | 45.911 | 4771 → 4747 |
| `nr_name_trgm` | yes | rare | Parallel Seq Scan | 96.20 | Bitmap Heap Scan, Bitmap Index Scan | 11.578 | 4771 → 2280 |
| `el_entity` | yes | common | Parallel Seq Scan | 6.16 | Index Scan | 0.007 | 1957 → 4 |
| `el_entity` | yes | rare | Parallel Seq Scan | 6.42 | Index Scan | 0.005 | 1957 → 4 |
| `rq_pending` | yes | first_page | Seq Scan | 1.21 | Index Scan | 0.013 | 91 → 3 |
