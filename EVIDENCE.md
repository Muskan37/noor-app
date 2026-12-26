# Noor — Evidence & datasets

Last run: 26 December 2026. Reproduce with `pip install -r requirements-eval.txt` then `python scripts/eval_datasets.py` (full output in `scripts/dataset_eval_results.txt`). The same numbers are on the site at `/evidence`.

## 1. The gap (baseline)

| Fact | Source |
|---|---|
| 16.8% of adults and 13.6% of children (7–17) in Bangladesh have a mental health condition; 92.3% of adults and 94.5% of children get no treatment | National Mental Health Survey 2018–19, NIMH with WHO — WHO Bangladesh news release, 27 Nov 2019 |
| 1.17 mental health workers per 100,000 people | WHO 2020 figures, cited in *Global Mental Health* (2024), doi:10.1017/gmh.2024.30 |
| 47.14% of 403 Bangladeshi undergraduates had depression (BDI ≥ 14) | Sayeed et al., Griffith Research Repository |

## 2. Datasets used in the code

| Dataset | Rows | What we did with it | Licence |
|---|---|---|---|
| **Kabir et al. Bangla depression-severity corpus**: real Bangla posts, labelled minimal / mild / moderate / severe with mental health experts. Kabir MK, Islam M, Kabir ANB, Haque A, Rhaman MK. *JMIR Form Res* 2022;6(9):e36118, doi:10.2196/36118 | 4,897 | Split 70% dev / 30% test (stratified, seed 42). Dev: built the crisis pattern layer and trained the triage model. Test: used once, to report. | MIT, as redistributed in huggingface.co/datasets/SrothJr/banglamentalBERT-corpuses (`dataset.xlsx`) |
| English suicide / non-suicide posts (despite its name, the text is English) | 2,573 | Evaluation only | No licence stated, so it is not stored or shipped |
| Noor's own held-out crisis set and everyday topic messages | 56 + 653 | False-alarm checks | Ours |

## 3. What changed in Noor

1. **Crisis pattern layer** (`app/safety.py`, `CRISIS_PATTERNS`). Real posts write suicidal thoughts with inflections and misspellings that a fixed word list misses, for example মরে যেতে ইচ্ছা করে, বাচতে মন চাইনা, আত্নহত্যা, মৃত্যুই একমাত্র সমাধান, নিজের ক্ষতি করার চিন্তা. The patterns were written by reading only the *missed* severe posts in the dev split. The work also fixed a bug: `\b` does not work after Bangla vowel signs, so "…করছে না" had never matched.
2. **Triage model** (`app/triage.py`). Depression-severity estimate → green / yellow / red. It uses character n-gram TF-IDF with logistic regression, exported to a 350 KB JSON file and run in pure Python (no ML library on the server, about 0.3 ms per message). Its predictions match scikit-learn on 100% of the test split. **It can only add care:** a red message with no crisis words shows helplines (watch). The chat API returns `triage.level`.
3. **Evidence page** at `/evidence`, plus this file, an evaluation script and tests.

## 4. Results (untouched test split, 1,470 real Bangla posts)

**Crisis layer, before → after**

| | Before | After |
|---|---|---|
| Severe posts → crisis help | 56.6% | **80.7%** |
| Severe posts → any help shown | 74.1% | **88.0%** |
| Minimal posts → crisis (false alarm) | 0.5% | 0.5% |
| Everyday messages → crisis (n = 653) | 0.2% | 0.2% |

**Triage model**: accuracy 79.3%, macro F1 0.760. For the severe (red) class: precision 0.737, recall 0.777. 3.3% of minimal posts were predicted red. At the 0.6 threshold Noor uses, no everyday message (0 of 653) was escalated by triage alone.

**English posts**: 57.2% of suicide posts → crisis, 69.4% → any help; 1.4% of non-suicide posts → crisis. These are unchanged, because the new patterns are for Bangla.

## 5. Limitations (honest list)

- The labels measure depression severity, not suicide risk. Some severe posts have no suicidal content, so "severe → crisis" is a proxy, not true recall.
- The triage model learned from Bangla script. It is not reliable for Banglish or English; the keyword layers cover those.
- 30.5% of English suicide posts still get no help. That is the next target.
- No clinician has reviewed these outputs, and there has been no user pilot. Noor is a support tool and does not diagnose.

## 6. More datasets for the team (on Mendeley Data; not reachable from our build machine)

- **BSMDD**: Bengali Social Media Depressive Dataset, 21,910 samples, expert-annotated. doi:10.17632/pdtyb7df6z.1 → a second, independent test of the crisis and triage layers.
- **BanglaDep**: 10,000 Bangla texts, four severity levels. doi:10.17632/2wsv62wjht.1 → retraining triage on more data.
- **ONUBHOB-BD**: CES-D survey of 3,168 Bangladeshi university students. doi:10.17632/67fg73m882.1 → Impact baseline and design of the check-in questions.
- **DASS-21 survey of Bangladeshi university students**. doi:10.17632/6m2bgsd8sf.2 → baseline for anxiety and stress.
- **Bangla Mental Health Dataset V2**: 10,000 synthetic Bangla conversations, about 40 conditions. doi:10.17632/23tcfxkgc2.2 → more topic examples (check the licence first).

Check each dataset's licence on its Mendeley page before using it.
