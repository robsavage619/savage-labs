# Evidence review: Murphy and Koehler, 2022

Rule under review: `cut_priority_retention` in `backend/src/shc/training/rules.py` ("In a Performance Cut the aim is holding strength and conditioning."; allowed action: word the aim as holding strength, add no automatic extra sets; fallback: report strength separately, leave body composition uncertain). Cited in [the engine plan](workout-engine-plan.md), "First evidence reviews".

## Access and what was read

- Source: the 13-page open-access PDF Rob supplied (`/Users/robsavage/Downloads/murphy2021.pdf`), all 13 pages read, including Figures 1-4, Table 1 and the reference list. Figure 2 and Figure 4 were re-rendered at higher resolution to read values.
- Not in the PDF and therefore not read: Supplementary Appendix 1 (search strings), Tables S1 and S2 (per-study participant and intervention details), Figure S1 (funnel plots). Anything that depends on those is marked as such.
- Locators below use the journal's page numbers (125-137) and the paper's own section, figure and table labels.

## Citation check

Murphy C, Koehler K. "Energy deficiency impairs resistance training gains in lean mass but not strength: A meta-analysis and meta-regression." Scand J Med Sci Sports 2022;32(1):125-137. DOI 10.1111/sms.14075 (p.125 header and the "How to cite" box on p.137). Received 15 June 2021, accepted 4 October 2021. Authors, year, volume, pages, DOI and topic all match the plan. Not a WRONG_CITATION. (PMID 34623696 is from the earlier metadata lookup; it does not appear in the PDF.)

## Design (full text)

| Item | What the paper says | Where |
| --- | --- | --- |
| Type | Systematic review, meta-analysis (Analysis A), comparative analysis of matched separate studies (Analysis B), and a pooled meta-regression of A and B. The two stated aims were the LM discrepancy between RT+ED and RT+CON, then strength. | Abstract; 2.1; p.126 |
| Search | PubMed and SportDiscus, current to June 2021. 560 records plus 2 from other sources, 438 after duplicates, 107 full texts, 38 eligible (7 for A, 31 for B). A second search without energy-deficit terms (24,826 records) supplied RT+CON matches for B. | 2.3; Figure 1 |
| Inclusion (both) | At least 3 weeks of RT done at least 2 times per week; no concurrent aerobic training (excluded because of interference with hypertrophy and strength); original research in English. | 2.2 |
| Inclusion (A) | Randomized controlled trials with at least one RT+ED condition and one RT+CON condition. | 2.2 |
| Inclusion (B) | Studies with only one condition, RT+ED or RT+CON. 25 of 31 RT+ED studies could be matched; 6 had no suitable match. 25 RT+ED studies were paired with 27 RT+CON studies, giving 52 studies. | 2.2; 2.3; Figure 1 |
| Matching (B) | Age, sex, study duration and RT characteristics matched (all p > 0.75). Body mass index could not be matched (p < 0.001). RT+ED groups averaged BMI 32.7 +/- 3.0 versus 27.5 +/- 3.6 for RT+CON. | 3.3; Discussion p.132 |
| LM measurement | DXA, with one Analysis A study using hydrostatic weighing (not allowed in B). Fat-free mass and LM were treated as equivalent. | 2.4 |
| Strength measurement | Repetition-maximum test (1RM, 3RM) or maximal voluntary contraction. Endurance tests excluded. Not expressed relative to body weight. | 2.4 |
| Effect size | Mean change divided by the within-group SD, small-sample corrected, reported as mean and 95% CI. Analysis in R with the robumeta package (robust variance estimation). | 2.5 |
| Heterogeneity and bias | I-squared and prediction interval. Bias judged by funnel-plot inspection and Egger's test, LM only (not run for strength, because few RT studies fail to improve strength). No study-level risk-of-bias tool is described. | 2.6 |
| Deficit estimate | Not taken from diet prescriptions (compliance is low and intake data were incomplete). Estimated from change in fat mass at about 9400 kcal per kg. LM change was left out of the calculation to avoid autocorrelation with the LM outcome. A version adding LM at about 1800 kcal per kg correlated r > 0.95 with the fat-mass-only version and gave similar regression results. | 2.8; p.129 |

## Participants and interventions

| | Analysis A | Analysis B |
| --- | --- | --- |
| Studies | 7 (1988-2018) | 52 (1992-2018): 25 RT+ED, 27 RT+CON |
| Participants | 282, in 16 groups | 1,213, in 57 groups |
| Age | 60 +/- 11 years | 51 +/- 16 years |
| Sex | 6 studies women only, 1 both | 10 studies men only, 24 women only, 18 both |
| Training status | All but one study sedentary or inactive; one did not specify | All but one study sedentary or inactive; one did not specify. Only one pair of studies explicitly described participants as resistance-trained. |
| RT duration | 8-20 weeks (13.3 +/- 4.4) | 3-28 weeks (15.8 +/- 6.0) |
| Sessions per week | 2-3 (2.9 +/- 0.3) | 2-4 (2.9 +/- 0.5) |
| Program | Whole-body; 4-13 exercises per session (8.3 +/- 2.4), 2-4 sets per exercise (2.7 +/- 0.4), 8-20 reps (11.3 +/- 4.1) | Whole-body; 4-14 exercises (8.2 +/- 2.6), 1-4 sets (2.7 +/- 0.6), 1-16 reps (10.1 +/- 1.9) |
| Effect sizes | LM: 16 from 16 groups in 7 studies. Strength: 18 from 12 groups in 5 studies. | LM: 44 from 44 groups in 37 studies. Strength: 44 from 30 groups in 28 studies. |

Sources: 3.1, 3.3, 2.4. Section 3.3 says whole-body routines were used in all included studies; the paper never analyzes split routines or sessions above 4 per week. The paper does not say how long the average deficit lasted beyond the study durations above.

## Results

| Outcome | Estimate | Locator |
| --- | --- | --- |
| A, LM, RT+ED vs RT+CON | ES = -0.58, 95% CI -0.92 to -0.24, p = 0.02; prediction interval -1.16 to 0; I-squared 0 or 63 (the text gives the two values without labeling which outcome) | Figure 2A; 3.2; 3.6 |
| A, strength | ES = -0.31, 95% CI -0.8 to 0.18, p = 0.28; prediction interval -2.22 to 1.6 | Figure 2B; 3.2 |
| A, moderators | Not run; only 7 and 5 studies | 3.2 |
| B, LM | RT+ED ES = -0.11, p = 0.03 (impairment); RT+CON ES = 0.20, p < 0.001. A formal test of the difference between the two sets of studies is not reported. | 3.4; Figure 3 |
| B, strength | RT+ED ES = 0.84, RT+CON ES = 0.81, both p < 0.001, both described as large and positive | 3.4; Figure 3C-D |
| B heterogeneity | I-squared 80-95, mostly between-study variability | 3.6 |
| Publication bias (LM) | Egger's z = 0.80, p = 0.42 (A); z = -0.21, p = 0.83 (B); funnel plots show spread from heterogeneity but no clear asymmetry | 3.6 |
| Deficits | Pooled RT+ED groups 567 +/- 350 kcal per day; RT+CON 92 +/- 116 kcal per day (about energy balance) | 3.5 |

Figure 2 sign convention: a negative effect favors RT without a deficit. Only the LM interval in A excludes zero. The strength interval runs from a large disadvantage (-0.8) to a small advantage (0.18), and the prediction interval is far wider.

## Meta-regression (the 500 kcal per day figure)

- Strength was not regressed. The authors cite the apparent absence of a relationship between deficit and strength in A and B (3.5). Regression ran on LM only. The model pools A and B; the count of points is not stated (16 plus 44 LM effect sizes from the table above would be 60, which is my sum).
- Model 1, deficit only (3.5; Figure 4): intercept ES = 0.16 (LM gain at energy balance); coefficient ES = -3.1 x 10^-4 per kcal per day, p = 0.02. The authors read this as 1000 kcal per day lowering the expected ES by 0.31, and a deficit of about 500 kcal per day (ES = -0.16) cancelling the 0.16 intercept, so predicted LM change is zero.
- So the 500 figure is the x-intercept of a fitted straight line (about 0.16 divided by 0.00031, which is my arithmetic and comes to roughly 520). It is not a tested cutoff and not a breakpoint. The authors say they modeled the relationship as linear and that a plateau is possible, but few studies exceeded 1000 kcal per day (Discussion p.131).
- Model 2, with covariates (Table 1; 3.5): deficit -0.0003 per kcal per day (p = 0.03); BMI -0.0243 per kg/m^2 (p = 0.03); age -0.0050 per year (p = 0.07); sex (0 = female, 1 = male) +0.0668 (p = 0.37); duration +0.0002 per week (p = 0.97). The deficit coefficient barely moved with covariates (-3.5 x 10^-4). Duration was also non-significant in RT+CON studies alone (ES = -0.005 per week, p = 0.39).
- Age: the authors state that a 500 kcal per day deficit and 30 years of aging give a similar predicted ES change (-0.15; Discussion p.132). That is the age coefficient times 30, with p = 0.07.
- Fit and uncertainty: no R-squared, residual heterogeneity or numeric CI for the 500 figure is reported. Figure 4's shaded 95% band is wide. Read by eye, the band around the zero line spans roughly 100 to 900 kcal per day; this is a visual estimate, not a reported number. Scatter around the line is large: several RT+ED points between about 300 and 500 kcal per day sit at ES -0.3 or below, and others between 400 and 1000 sit above zero.
- Which studies drive it: not reported. The Figure 4 points are not labeled by study, and no leave-one-out or influence analysis is described. The points above 1000 kcal per day are very few (one near 1700). One RT+CON point is plotted near 550 kcal per day, which hints at noise in the estimated deficit.
- Measurement coupling (my observation): the deficit is derived from fat-mass change and the outcome is fat-free mass from the same DXA scan. The authors handled the overlap by leaving LM out of the deficit calculation; shared scan error is not discussed.
- Mapping to confounding: BMI could not be matched between RT+ED and RT+CON study pools (3.3), so deficit is entangled with higher BMI in the evidence base. The authors say this difference may have strengthened the observed relationship (Discussion p.132).

## Authors' stated limitations (Discussion, p.132-133)

- Analysis A rests on a small literature pool; Analysis B groups come from different studies and cannot match randomized comparisons. Only 25 of 31 RT+ED studies could be matched, and weight status could not be matched.
- DXA machines and protocols differ between studies.
- Energy availability could not be quantified; the deficit comes from body-composition change, and only diet-induced deficits without aerobic training were studied.
- Protein intake was not analyzed because few studies reported actual intake and reporting varied.
- Most studies were of women, and several mixed-sex studies did not report the sex split, so the sex moderator is weak.
- Experienced lifters are almost absent. The authors say there is not enough data on experienced lifters training in a deficit, and it is unclear whether the strength result would hold for them (Discussion p.132). They also note one of the two negative strength effects in their analysis came from the single resistance-trained study.
- The paper shows an association, not a mechanism.

Additional issues I found: the abstract gives the A LM effect as -0.57 while Results and Figure 2A give -0.58. Section 3.3 gives Analysis B durations of 3-28 weeks while the Discussion says 3-26 weeks. The PRISMA box excludes 70 of 107 full texts (37 + 26 + 7) yet reports 38 eligible, not 37. Group counts for strength (12 groups for 18 effect sizes in A; 30 groups for 44 in B) do not add up. There is no formal study-level risk-of-bias tool and no stated second reviewer for screening or extraction. None of these changes the headline, but they lower confidence in the bookkeeping.

## Check of the old abstract-only draft

Confirmed against the full text: citation; design (A parallel RT+CON, B matched across studies, pooled meta-regression); A and B effect sizes (apart from the -0.57 versus -0.58 mismatch above, which is the paper's own); strength ES -0.31, p = 0.28; B strength 0.84 versus 0.81; the 500 kcal per day sentence.

Corrected or resolved:
- The old draft said RCTs of "RT in a deficit for 3 weeks or longer" were included. Full text: RT of at least 3 weeks at 2 or more sessions per week, no aerobic training, RCTs required for A only.
- Threshold or fitted slope: it is a fitted linear slope; 500 is where the line crosses zero LM change.
- "Training status unread": it is now read. Participants were almost entirely sedentary or inactive. There is no trained-versus-untrained analysis.
- "Age mix unread": 60 +/- 11 (A), 51 +/- 16 (B). Mostly women.
- "Analysis B compared qualitatively": the paper calls it qualitative in the abstract and "comparative quantitative analysis" in 2.5.2; it does produce pooled ES per condition, but no formal test between conditions is reported.
- The old draft's note that the 500 figure depends on how the deficit was defined is borne out: it depends on a fat-mass-to-kcal conversion.
- "Online 13 Oct 2021" in the old citation line is not on the PDF; dropped.
- The conditioning half of the rule: aerobic and concurrent training were excluded by design, so conditioning is not just unaddressed but deliberately outside the evidence.

## Answers

**(a) Does it support "holding strength is the realistic aim under a deficit"?** Weakly, and only for untrained people. In mostly sedentary, overweight, older adults, strength rose strongly under a deficit (B: ES 0.84 versus 0.81 without a deficit) and the A comparison did not reach significance (ES -0.31, CI -0.8 to 0.18, five studies). That makes holding strength a modest target for that group. The CI does not exclude a sizable disadvantage, and p = 0.28 is not evidence of equivalence. For trained lifters the paper has essentially no data (one pair of studies), and the authors themselves flag that the result may not carry over. The paper measures strength gain, not retention.

**(b) Does it support "stable lifts alone cannot establish muscle retention"?** Yes in direction, at group level, in novices. The authors state that strength rose despite impaired LM gains or even LM losses and attribute this to neural adaptation (Discussion p.132); B shows LM slightly down (-0.11) while strength rose by 0.84. Caveats: the paper's dissociation is "strength up, LM flat or lower," not "strength unchanged, LM impaired"; novices gain strength neurally, which is not Rob's situation; the data are group means with no within-person link; LM is DXA fat-free mass, which includes water and glycogen (that last point is my inference, the paper only says LM and fat-free mass were treated as equal). The rule's fallback (report strength separately, leave body composition uncertain) is the correct response to the gap.

**(c) Trained lifters and deficits under about 500 kcal per day; weight on the 500 figure.** The paper gives no trained-lifter estimate. Its regression predicts LM change between +0.16 and 0 ES for deficits between 0 and 500 kcal per day in this population, but that is a fitted line in sedentary, mostly female, higher-BMI adults whose energy-balance gain (intercept 0.16) comes mostly from novices. A trained man starts with less room to gain, so the same slope would cross zero at a smaller deficit (my inference, not tested). I would carry the 500 figure as a rough anchor from one linear fit with a wide, unreported interval, deficits estimated from fat mass, no study-level influence check, and thin data above 1000, not as a threshold. It is evidence that LM accretion falls as the deficit grows; it is not evidence that 500 is safe for retention in a lifter.

**(d) Applicability to a trained man in his 40s, moderate deficit, lifting 4 days per week.** Partial at best. Matches: RT in a diet-induced deficit; his age sits within the B spread (51 +/- 16); a moderate deficit lies within the pooled RT+ED mean of 567 +/- 350 kcal per day. Mismatches: training status (sedentary versus trained); mostly women and few men-only studies; higher BMI than his control comparison, and BMI was a significant covariate; session frequency averaged 2.9 per week of whole-body work, so 4 days per week is at the edge of the range and a split is untested; no concurrent aerobic or court load; protein intake not analyzed; no information on sets or volume as a lever, so "add no automatic extra sets" is neither supported nor contradicted. The conditioning half of the rule has no support from this paper.

## Support for the rule

- "The aim is holding strength": weak support in untrained adults; no direct support in trained adults.
- "and conditioning": no support (excluded by design).
- "Stable lifts alone cannot establish muscle retention": directional support at group level in novices.
- "Add no automatic extra sets": not addressed. The conservative wording is not contradicted.
- Fallback "report strength separately, leave body composition uncertain": consistent with the paper's own limits.

VERDICT: VERIFIED_WEAK (supported from the full text: a deficit impairs LM accretion under RT, strength gains were not significantly impaired in mostly sedentary, older, mostly female, higher-BMI adults, and strength rose while LM did not, which backs the "lifts alone cannot show retention" line in direction; not supported: strength holding in trained lifters (one study pair, and the authors flag that it may not carry over), retention as opposed to gain, the conditioning half of the rule, any effect of set count, and the transfer of the roughly 500 kcal per day figure, a linear x-intercept with an unreported interval, to a trained man in his 40s; supplementary tables, search strings and funnel plots were not in the PDF)
