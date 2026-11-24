# The relationship model averages linear predictors at original society locations, never probabilities or coordinates.
language_projection <- function(data) {
  projection <- observation_projection(data$language_object_key, data$weight)
  stopifnot(all(data$y == data$y[projection$first][projection$index]))
  projection
}

language_average_predictors <- function(x, projection) {
  # Sparse multiplication returns an S4 Matrix; output draws use base matrices.
  t(as.matrix(projection$W %*% t(x)))[,projection$index,drop=FALSE]
}

language_prepared <- function(prepared) {
  projection <- language_projection(prepared$data)
  result <- prepared
  result$data <- prepared$data[projection$first,,drop=FALSE]
  result$data$weight <- 1
  result$design <- projection$W %*% prepared$design
  result$B <- if(!is.null(prepared$B)) projection$W %*% prepared$B
  result$A_spatial <- if(!is.null(prepared$A_spatial)) projection$W %*% prepared$A_spatial
  for(p in prepared$metadata$backend$fixed) {
    result$data[[p$column]] <- as.numeric(result$design[,as.integer(p$column_index)+1L])
  }
  result
}
