# Standards Q&A evaluation

| metric | value |
|---|---|
| questions | 25 |
| answerable | 23 |
| unanswerable | 2 |
| k | 8 |
| retrieval_hit@1 | 0.826 |
| retrieval_hit@3 | 1.0 |
| retrieval_hit@8 | 1.0 |
| grounded_correct | 1.0 |
| grounded_wrong | 0.0 |
| cited_expected_code | 1.0 |
| grounded_withheld | 0.0 |
| closed_book_correct | 0.652 |
| abstained_on_unanswerable | 1.0 |
| model | gemini-3.5-flash |
| kb_mode | local |

| id | hit@k | grounded | value | cited | closed-book |
|---|---|---|---|---|---|
| Q01 | True | correct | 100 km/h | IRC:SP:84-2019 p.19 | 100 km/h |
| Q02 | True | correct | 60 m | IRC:SP:84-2019 p.19 | 60 m |
| Q03 | True | correct | 3.5 m | IRC:SP:84-2019 p.19 | 3.5 m |
| Q04 | True | correct | 15 years and 20 msa | IRC:SP:84-2019 p.56 | 15 years and 20 msa |
| Q05 | True | correct | 30 years | IRC:SP:84-2019 p.56 | 30 years |
| Q06 | True | correct | not be permitted | IRC:SP:84-2019 p.56 | No |
| Q07 | True | correct | 5.5 m and 20 m | IRC:SP:84-2019 p.23 | Vertical: 5.5 m, Horizontal: 20 m |
| Q08 | True | correct | 4 m | IRC:SP:84-2019 p.23 | 4.0 m |
| Q09 | True | correct | 3.0 m | IRC:SP:84-2019 p.216 | 0.50 m |
| Q10 | True | correct | 7 m | IRC:SP:84-2019 p.113 | 7.0 m |
| Q11 | True | correct | 180 m | IRC:SP:84-2019 p.170 | 180 m |
| Q12 | True | correct | 30 m | IRC:SP:73-2018 p.24 | 24 m |
| Q13 | True | correct | 45-60 m | IRC:SP:73-2018 p.24 | 60 m |
| Q14 | True | correct | 60 km/h and 40 km/h | IRC:SP:73-2018 p.24 | 50/40 km/h and 40/30 km/h |
| Q15 | True | correct | 2.5 m | IRC:SP:73-2018 p.25 | 1.5 m |
| Q16 | True | correct | 5.5 m | IRC:SP:73-2018 p.29 | 5.5 m |
| Q17 | True | correct | 10 years | IRC:SP:19-2020 p.22 | 10 years |
| Q18 | True | correct | 15/20/30 years | IRC:SP:19-2020 p.22 | 15 to 20 years |
| Q19 | True | correct | 20 years | IRC:37-2018 p.24 | 20 years |
| Q20 | True | correct | 30 years | IRC:37-2018 p.24 | 20 years |
| Q21 | True | correct | 60 m | IRC:SP:87-2019 p.19 | 60 m |
| Q22 | True | correct | 1750 mm | IRC:SP:13-2022 p.51 | 0.6 m |
| Q23 | True | correct | Detailed Design Stage | IRC:SP:88-2019 p.19 | Preliminary Design Stage |
| Q24 | None | abstained (correct) |  |  p. | Rs. 0.65 per km |
| Q25 | None | abstained (correct) |  |  p. | 1 station per 25 km |
