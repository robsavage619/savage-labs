# Evidence review: Nunes et al., 2021 (exercise order)

Rule under review: `hold_benchmark` in `backend/src/shc/training/rules.py`. "The benchmark lift stays first so it can be compared with last time." Basis `population_evidence`. Registry limit text: "Trained adults; early placement favors strength practice for that lift only." Allowed action: keep the benchmark as opener, never changes load or sets.

Plan context: `docs/coach/workout-engine-plan.md`, "First evidence reviews", row "Exercise order and dose".

## Read status

Full text read, all 23 PDF pages including Tables 1 and 2 and Figures 1 and 2. File: `/Users/robsavage/Downloads/nunes2020.pdf`, supplied by Rob.

- The PDF is the accepted author manuscript (watermarked "Accepted Manuscript"), not the typeset journal article. Its cover page says the accepted version was posted online 20 Feb 2020. Page citations below are the manuscript's own page numbers (PDF page minus 1).
- The manuscript carries no journal volume or page range, so "21(2):149-157" and the 2020-02-28 online date in the earlier draft came from PubMed and cannot be confirmed from this PDF. The cover cites the paper as 2020.
- The forest plots (Fig 2) print no numeric labels at readable resolution. Per-study effect sizes are not extracted; only the pooled numbers in the text are used.

## Citation check

Confirmed from the cover page and p1: Nunes JP, Grgic J, Cunha PM, Ribeiro AS, Schoenfeld BJ, de Salles BF, Cyrino ES. "What influence does resistance exercise order have on muscular strength gains and muscle hypertrophy? A systematic review and meta-analysis." Eur J Sport Sci. DOI 10.1080/17461391.2020.1733672. Funding: none; conflict of interest: none (p15).

## What the paper did

| Item | Finding | Source |
| --- | --- | --- |
| Design | Systematic review and random-effects meta-analysis, PRISMA, Hedges' g, Comprehensive Meta-analysis v3. Significance at p < 0.05, results as g with 95% CI. | Methods, pp4, 7 |
| Search | PubMed/MEDLINE, Scopus, Scielo, SPORTDiscus on 13 Feb 2020, plus reference-list screening and Google Scholar forward tracking. Selection by two authors independently. | Methods, p4 |
| Inclusion criteria | English or Portuguese; longitudinal comparison of different within-session exercise orders on dynamic strength and/or hypertrophy; at least two exercises; intervention of at least 6 weeks. | Methods, p5 |
| Study flow | 2,327 results screened in the text; Fig 1 shows 1,748 screened after de-duplication and 1 full text excluded. Ten studies found, one dropped as duplicate data, two added from the authors' library: 11 final. | Results p8, Fig 1 |
| Participants | 268 total, mean 12 per group (range 8 to 19). Mean duration 9 weeks (range 6 to 12). | Results p8 |
| Training status | 3 of 11 trained (at least 6 months of RT experience): Assumpcao 2013, Fisher 2014, Pina 2013. The rest untrained, including Judo athletes (Saraiva 2014) judged not resistance-trained. | Methods p6, Results p8 |
| Age | 7 young (18 to 39), 1 middle-aged (Fisher 2014; 40 to 60 band), 3 older (60 or more: Cardozo, Pina, Tomeleri). | Methods p6, Results p8, Table 1 |
| Sex | Text: 2 female-only (Nazari, Tomeleri), 1 mixed (Fisher), the rest male-only. The text lists Cardozo as male-only, but Table 1 and the reference title say older women, so the paper contradicts itself there. | Results pp8-9, Table 1, p16 |
| Interventions | Each group did one fixed order for the program. MJ-to-SJ versus SJ-to-MJ (Saraiva: upper-to-lower versus lower-to-upper body). Frequency 2 or 3 sessions per week, none at 4. Sets 1 to 4 per exercise at 3 to 15RM ranges, some linear or undulating periodization. Example: Assumpcao 2013, A/B split 2 days/week, 3 sets of 8 to 12RM, 6 weeks. Fisher 2014, 1 set of 8 to 12RM, 2 days/week, 12 weeks. | Table 1 (p18) |
| Comparator | The opposite exercise order, same exercises. | Table 1 |
| Strength outcome | 1RM or 10RM in the exercises used in training ("RM-strength tests specific to the program"). | Results p9, Discussion p12 |
| Hypertrophy outcome | Site-specific: B-mode ultrasound muscle thickness (Avelar, Simao, Spineti). Indirect: DXA, plethysmography, bioimpedance, skinfolds. | Methods pp5, 7, Results p9 |
| Quality | TESTEX, max 15. 8 studies excellent (12 to 15), 3 good (9 to 11), none fair or poor. Table 2 totals: 9, 10, 11, 12 (x6), 13. The paper says the average was 12; the Table 2 totals average 11.5. | Methods p6, Results p9, Table 2 (p19) |
| TESTEX gaps | Item 3 scored 0 in all 11 studies and item 6b scored 0 in all 11 (the manuscript does not name the items). Three studies did not report adherence and in three it was unclear whether training was supervised. | Table 2, Discussion p14 |
| Publication bias | Funnel plot not explored because fewer than 10 studies. No other publication-bias test is reported. | Methods p7 |
| Heterogeneity | I-squared; under 50% low, 50 to 75% moderate, over 75% high. | Methods p7 |

Internal inconsistency: Results p9 says strength was measured by 1RM in Avelar, Fisher and Pina too, but the strength meta-analysis uses 8 studies that exclude them, and Table 1 marks no strength-test exercises for those three. I treat the 8-study list (Results p9) as the strength set.

## Pooled results

Positive g favors MJ-to-SJ for the first two strength comparisons (Methods pp6-7). Eight studies fed strength, seven fed hypertrophy (Results pp9-10). Saraiva was left out of the MJ versus SJ comparisons because it compared upper-body-first with lower-body-first, so those two comparisons rest on seven studies by inference.

| Analysis | g | 95% CI | p | I-squared | Source |
| --- | --- | --- | --- | --- | --- |
| Strength, all tests, MJ-to-SJ vs SJ-to-MJ | -0.11 | -0.32, 0.10 | 0.306 | 67.5% (moderate) | Results p10 |
| Strength in MJ exercises, favors MJ first | 0.32 | 0.02, 0.62 | 0.034 | 0% | Results p10 |
| Strength in SJ exercises, favors SJ first | -0.58 | -1.11, -0.05 | 0.032 | 0% | Results p10 |
| Specificity (first-placed exercise gains more), all exercises | 0.45 | 0.09, 0.81 | 0.014 | 37.4% | Results p10, Fig 2A |
| Specificity, machine-based only | 0.45 | 0.09, 0.81 | 0.015 | 33.6% | Results p10 |
| Specificity, free-weight only | 0.50 | 0.02, 1.00 | 0.018 | 58.1% | Results p10 |
| Hypertrophy, site-specific | -0.02 | -0.45, 0.41 | 0.937 | 0% | Results p10 |
| Hypertrophy, indirect | 0.06 | -0.27, 0.39 | 0.734 | 0% | Results p10 |
| Hypertrophy, combined | 0.03 | -0.26, 0.31 | 0.862 | 0% | Results p10, Fig 2B |

Hypertrophy sensitivity checks (drop the skinfold study; use muscle thickness or lean mass from Avelar) stayed near zero, with CIs spanning roughly -0.3 to 0.45 (Results pp10-11). One CI is printed as "-0.6, 0.33", which looks like a typo for -0.06 or -0.60, so I do not rely on it. The strength analyses had no sensitivity or leave-one-out analysis. By eye, Fig 2A shows Dias 2010 with a visibly larger effect than the other studies.

The all-strength result (g -0.11, null) is the pooling of MJ and SJ outcomes that point in opposite directions (0.32 and -0.58). That is my reading of why the pool is null; the paper reports the numbers and says there was no difference when all tests were combined.

## Authors' practical recommendations and stated limitations

Recommendations:
- Their conclusion (p14): "that exercise should be performed at the beginning of the training session" to optimize strength gain in a given exercise. EO should be prioritized to the trainee's goal (Discussion p11, following Simao 2012).
- The specificity principle may matter most for people chasing maximal strength, "especially powerlifters and weightlifters" (p11).
- For hypertrophy, similar results seem achievable regardless of order (p11, p14).
- Their stated mechanism: putting an exercise first allows higher external loads in it, and the higher loads seem to carry over to larger strength gains (p11). The fatigue discussion (pp11-12) is also acute-performance based.

Limitations the authors state:
- Every included study tested strength with RM tests specific to the program. Non-specific tests (isokinetic, isometric) are untested; if order does not matter there, order could be more flexible (p12).
- Few studies on the topic; more research needed (p12).
- Ultrasound sites were mostly muscles that are synergists in the multi-joint lift, so the hypertrophy comparison is weak for the muscle actually being targeted; only Avelar 2019 (6 weeks, quadriceps) tested the same muscle (pp12-13).
- Indirect hypertrophy methods may be too coarse to see subtle differences (p13).
- Adherence and supervision reporting gaps in 3 studies each (p14).

## Old draft, claim by claim

- "11 studies, good-to-excellent quality": correct (8 excellent, 3 good). Added: only 8 fed strength and 7 fed hypertrophy.
- Effect sizes and p-values from the abstract (-0.11/0.306, 0.32/0.034, -0.58/0.032, 0.03/0.862): all correct against Results p10. The "no CIs seen" gap is now filled.
- "Four databases, random-effects, Hedges' g, TESTEX": correct.
- "Sign convention ambiguous": resolved. Positive means MJ-to-SJ benefit for the strength-order comparisons (pp6-7). The hypertrophy sign convention is not stated in Methods, but that result is null either way.
- "Population, time horizon, funding unknown": now known (268 participants, 6 to 12 weeks, no funding).
- "Studies enrolled trained lifters?" The draft left this open. Answer: mostly not. This contradicts the registry limit text "Trained adults" (see below).
- Draft "choosing order for strength priority costs nothing in size terms": supported only loosely. The hypertrophy CIs are about plus or minus 0.3 to 0.45, and the measured muscles were often synergists (pp12-13).
- Draft "the single-joint and multi-joint effects each rest on p near 0.03, which is not strong": supported; the CI lower bounds are 0.02 and -0.05.
- Online date 2020-02-28: not confirmable from this PDF (cover shows 20 Feb 2020 accepted version).

## Answers

**(1) Does it support "exercises performed earlier in a session gain more strength"?** Yes, with a modest strength of evidence. The specificity analysis pools 8 studies: g 0.45, CI 0.09 to 0.81, I-squared 37.4% (Results p10, Fig 2A). Subgroups hold up (machine 0.45; free weight 0.50, I-squared 58.1%). The lower CI bounds sit near zero, groups were small (8 to 19), and only 1 of the 8 strength studies used a trained sample (Assumpcao 2013, 16 participants by my sum of Table 1 group sizes, 6 weeks). Six of the eight were untrained, plus one Judo-athlete study. Horizon: 6 to 12 weeks, mean 9 across all 11. The outcome is gain in a 1RM or 10RM test of that same exercise, not general strength.

**(2) Does it say anything about keeping the same lift first across sessions for comparability or progress tracking?** No. I found nothing on comparing one session with the previous one, tracking, or benchmarking. The outcomes are pre-to-post program tests, and each group held one fixed order for the whole program (Table 1). The closest adjacent point is the authors' observation that the first position permits higher loads (p11), plus the introduction's remark that real programs adjust loads to exercise position (p3). That makes position a cause of load capacity, which would logically favor holding position constant for like-for-like comparison. That is my inference, not a claim or test in the paper.

**(3) Applicability to a trained man in his 40s lifting 4 days a week.** Weak and indirect.
- Only one study (Fisher 2014) is in the 40 to 60 band: trained, mixed-sex, 12 weeks, 1 set per exercise, 2 days a week, and hypertrophy only (it contributes no strength test in the 8-study set).
- The one trained strength study is young men at 6 weeks, 2 days a week.
- No included program ran 4 days a week, and the programs used 1 to 4 sets per exercise at 3 to 15RM ranges.
- The mechanism (first slot allows heavier loads in that lift) does plausibly carry over to an experienced lifter, but the paper did not test it in one.
- Hypertrophy order-neutrality has wide CIs and limited relevance to the measured muscles, so it does not say that order is irrelevant to size for this lifter.

## Does it support the narrow rule?

Half of it. The "stays first" half has support: the lift placed first gains more strength in that lift over roughly 9 weeks (g 0.32 for MJ lifts, CI 0.02 to 0.62, if the benchmark is a compound lift; 0.45 overall), mainly in untrained samples. The "so it can be compared with last time" half is not in the paper at all, and the paper cannot back it. Two edits follow, which I did not make because I was told to edit only this file:
- The `hold_benchmark` rationale should be labeled a measurement or design heuristic, with the paper cited only for early placement favoring strength practice of that lift.
- The registry limit text "Trained adults" is not supported; the evidence base is mostly untrained adults over 6 to 12 weeks.

VERDICT: VERIFIED_WEAK (full text read; supports only that the lift placed first gains more strength in that same lift over 6 to 12 weeks, mostly in untrained adults. Unsupported: the "so it can be compared with last time" half, which the paper never addresses, and the "Trained adults" limit wording.)
