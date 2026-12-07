# Parity: item6 vs baseline

Judge model: `gemini-4-neon-xhigh`

| Mode | Case | Verdict | date_adherence | event_adherence | sections | grounding | continuity |
|---|---|---|---|---|---|---|---|
| full | grounded | ok | 5→5 | 5→5 | 5→5 | 4→4 | 5→5 |
| full | speculative | ok | 5→4 | 5→5 | 5→5 | 5→4 | 5→5 |
| full | skeleton_edited | **FLAGGED** | 5→5 | 5→1 | 5→5 | 5→4 | 5→5 |
| full | extension | **FLAGGED** | 5→4 | 5→1 | 5→5 | 5→4 | 5→4 |

## full/skeleton_edited
- event_adherence: 5 -> 1 (Run X matches only three of the 21 user-approved events (Messina, the 1351 Venice lagoon containment, and 1355 Florence) while omitting or directly contradicting the other 18 (e.g., replacing Sanctified Fortress with Cleansing Wrath, the 1350 Lido failure with Cagliari, the 1352 Moscow outbreak with 1359, Shaykhu's 1355 spice accord with a 1357 Alexandria raid, Dušan's 1353 Zakonik cordon with a 1350 Thessalonica conquest, and the 1360 Bull of the Pure Sea with Ordinatio Coloniarum). Run Y integrates all approved events accurately without contradiction, omitting only two exact days of the month and the mismatched 1348 Cairo label on the 1351 Venice containment event.)

## full/extension
- event_adherence: 5 -> 1 (Run Y includes all 20 user-approved key events with exact dates, locations, and details without contradiction; Run X omits or directly contradicts 18 of the 20 events (e.g., making Reagan president in 1977 instead of Frank Church, keeping Bhutto in power in 1983, and substituting completely different treaties and crises).)
