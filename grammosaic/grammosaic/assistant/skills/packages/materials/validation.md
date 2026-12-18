# Evaluating an auxiliary measurement or a search procedure

Start with the prediction that would actually be useful. A new society of a recorded language, a new language, a new family and a new area are different tests. Check the original unit behind repeated pairs. Match the information available at prediction time, including what might be known about other members of a group.

## Nominate before evaluating

Use catalogues, codebooks and the relevant literature to propose coherent sets of measurements. Record the proposed mechanism or documentation effect, source, unit, time and reason for expecting information on the unrecorded cases. Check conditions of applicability, subsetting, equivalent definitions, recodings, common source observations, future information and proxy levels. A variable can diagnose observation practices but be unusable at the point of prediction. Similarity in training can prompt inspection. It cannot decide equivalence.

Use exploration.imputation with mode=coverage for a target and auxiliary columns on a frozen sample. Compare the entire eligible frame with the joint sample. Inspect missing and known groups separately for missing auxiliaries, new categories, out-of-range values and distance to the nearest complete known profile. Profiles are descriptive. Changes motivated by full-data outcomes or previous test scores make the exercise exploratory.

## Choose the experiment

For a fixed mixed-profile neighbour check, exploration.masked_prediction compares the same scorable units against training frequencies or a median. Inspect shared endpoints. A held-out area can still have languages seen in training.

For custom procedures, code.execute accepts assessment plus one named input. Use prediction_input from the coverage (eligible) or masked prediction (joint) receipt, or supply one CSV or JSON row per original target. The assessment fields are:

- unit and target are column names (unit_id and target on a prediction_frame). kind is numeric, categorical or ordinal. For the latter two, give levels in codebook order using the stored scalar types. CSV categories are strings. Exclude missing codes.
- auxiliaries is a list. Each item supplies the exact column name in name, kind (numeric or categorical), rationale, available (at_prediction, later, unknown), relation (distinct, target_recoding, same_record, derived_from_target, near_copy, conditioning, different_level, unresolved), optional upstream column names in sources and optional group. Only usable distinct nominations are released. Use audit for grouping columns such as language, family and area.
- designs contains named objects. In blocks, the first field defines whole held-out groups. Additional fields remove shared training units. In within, each joint cell needs a training peer. Give folds for grouped partitions or omit for separate groups. Compare counts, training exclusions, same-endpoint overlaps and failures. State the seed.
- strategy is fixed or training_selection. Keep discovery, target-informed transformations, tuning and candidate ranking inside each training phase, including internal validation with suitable groups. Allow a simple baseline to win. A fixed shortlist tests only the procedure starting from that shortlist. Freeze the full eligible catalogue if evaluating its search. Use origin=exploratory after looking at outcomes. declared_in_advance records a declaration about the design, not proof. Neither conversation recall nor an earlier full-data analysis can be part of blind training.

## Run and interpret

Save one script for all folds. In Python import run_worker from grammosaic.research.prediction_worker and call run_worker(fit, predict). fit(rows, task) returns a JSON model, a list of selected names (all released names if fixed) and an audit of the decisions. Rows have local id, x, y and anonymized groups for audit fields. task supplies kind, levels, seed, strategy and candidates with kind and group. predict(model, rows, task) receives fresh local id and selected x only. Return an object keyed by id, with a number or an array of probabilities in level order, or {"reason": "..."} for unsupported cases. Record unavailable profiles and selection failures. Use background execution with enough time for both processes per fold.

In R, source(Sys.getenv("WORKBENCH_PREDICTION_R")) and call run_worker(fit, predict). Return list(model=..., selected=character vector, decisions=...) from fit and a list named by local ids from predict. To manage native model files directly, read input.json (phase, rows, seed, task). The fit phase writes outputs/model as bytes plus outputs/training.json with selected and decisions. The predict phase reads files/model and writes outputs/predictions.json with the same prediction contract. The scorer alone holds the original frame during execution.

Read assessment.science.json for paired differences, support, overlap and original records. Positive improvement means lower mean loss (absolute error, multicategory quadratic loss or ordered cumulative loss). Compare denominators and failures before comparing scores. Examine calibration where probabilities matter. Validate the data actually to be completed separately. Cite the returned method references for the procedures used. Good predictions on known cases do not establish identification, unbiased estimates or calibrated uncertainty in the genuinely missing cases.
