# Direct certificate measurements

Checker `d2b6693c34be567cb821f3f2ad9603a2462c9cd2052470744a9274003d61a014`

Search limit 32,767 nodes per question. The cap column includes the proposal work limit. Figures in the four split columns are leaves. A dash indicates no accepted tree.

| Contract | Support | Proposal cap | Priority | Frozen | Hindsight | Dynamic | Automatic split |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `axis_fifo` | 21 | 19,656 | — | — | — | 6,557 | dynamic |
| `axis_register` | 9 | 32,767 | 58 | 58 | 56 | 41 | dynamic |
| `easyaxil` | 6 | 32,767 | 14 | 14 | 14 | 11 | priority |
| `easyaxil_reset` | 11 | 32,767 | 332 | 332 | 348 | 88 | dynamic |
| `ibex_counter` | 35 | 32,767 | 36 | 36 | 36 | 36 | dynamic |
| `picorv32` | 7 | 32,767 | 8 | 8 | 8 | 8 | dynamic |
| `skidbuffer` | 8 | 32,767 | 41 | 38 | 25 | 24 | dynamic |
| `skidbuffer_reset` | 9 | 32,767 | 48 | 77 | 49 | 42 | dynamic |
| `uart_now` | 25 | 32,767 | 26 | 26 | 26 | 26 | dynamic |
| `uart_rx` | 25 | 4,935 | — | 62 | 26 | 26 | dynamic |

## Coverage and replay

Closed direct questions out of ten were 8 with priority, 9 with frozen votes, 9 with hindsight and 10 with dynamic votes. Automatic preparation requested advice on 9 contracts. It included and replayed the direct question on 10.

The four fixed-cohort rows contain `axis_register`, `easyaxil`, `easyaxil_reset`, `ibex_counter`, `picorv32`, `skidbuffer`, `skidbuffer_reset`, `uart_now`.

| Batch | Questions | Bytes | Trials | Median CPU ms | Median wall ms | Peak child MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `separate` | 132 | 84,451 | 4 | 512.88 | 9,004.68 | 745.3 |
| `auto` | 133 | 144,336 | 4 | 546.60 | 12,032.39 | 733.9 |
| `forced` | 10 | 69,322 | 1 | 584.39 | 11,319.44 | 797.1 |
| `priority` | 8 | 11,325 | 4 | 516.71 | 9,376.61 | 705.8 |
| `frozen` | 8 | 11,499 | 4 | 489.83 | 10,223.25 | 728.2 |
| `hindsight` | 8 | 11,350 | 4 | 531.37 | 9,807.49 | 769.5 |
| `dynamic` | 8 | 9,609 | 4 | 513.61 | 8,854.12 | 762.7 |
| `extra_static` | 2 | 27,684 | 1 | 464.19 | 8,059.72 | 666.6 |

See the [protocol](README.md) for the contents of each batch and [raw observations](results.json) for individual timings. Only compare rows with the same models and scope.
