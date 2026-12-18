# Source this helper from WORKBENCH_PREDICTION_R in an isolated assessment.
# The serialized R object is exchanged only by processes running the same script.
run_worker <- function(fit, predict) {
  request <- jsonlite::fromJSON("input.json", simplifyVector=FALSE)
  task <- request$task
  task$seed <- request$seed
  if (identical(request$phase, "fit")) {
    fitted <- fit(request$rows, task)
    if (!all(c("model", "selected") %in% names(fitted)) || !is.character(fitted$selected))
      stop("Return list(model=..., selected=character vector, decisions=...).")
    saveRDS(fitted$model, "outputs/model")
    jsonlite::write_json(list(selected=I(fitted$selected), decisions=fitted$decisions),
      "outputs/training.json", auto_unbox=TRUE, digits=NA, null="null")
  } else if (identical(request$phase, "predict")) {
    values <- predict(readRDS("files/model"), request$rows, task)
    if (!is.list(values) || is.null(names(values)) || anyDuplicated(names(values)))
      stop("Return a list of predictions named by the local record ids.")
    jsonlite::write_json(values, "outputs/predictions.json", auto_unbox=TRUE,
      digits=NA, null="null")
  } else stop("Use code.execute with assessment for this script.")
}
