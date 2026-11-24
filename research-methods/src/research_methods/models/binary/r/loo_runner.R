# Attached PSIS-LOO uses the sealed fit's joint material, never samples or fits.
args <- commandArgs(trailingOnly=TRUE)
stopifnot(length(args)==3L,args[[1]]=="loo")
input_dir <- normalizePath(args[[2]],mustWork=TRUE)
output_dir <- normalizePath(args[[3]],mustWork=TRUE)
request <- jsonlite::fromJSON(file.path(output_dir,"request.json"))
manifest <- jsonlite::fromJSON(file.path(input_dir,"manifest.json"))
result <- jsonlite::fromJSON(file.path(input_dir,"result.json"))
stopifnot(identical(manifest$id,request$result_id),identical(result$input_id,request$input_id),
  identical(result$joint_posterior,request$joint_posterior))
posterior_path <- file.path(input_dir,request$joint_posterior$file)
sha <- substr(system2("sha256sum",shQuote(posterior_path),stdout=TRUE)[[1]],1,64)
stopifnot(identical(sha,request$joint_posterior$sha256))
saved <- jsonlite::fromJSON(posterior_path)
stopifnot(identical(saved$input_id,request$input_id))
runner <- sub("^--file=","",grep("^--file=",commandArgs(),value=TRUE)[[1]])
source(file.path(dirname(normalizePath(runner)),"loo.R"))
data <- data.frame(language_object_key=saved$language_keys,y=saved$observed_y)
value <- psis_language_loo(language_log_likelihood(saved$linear_predictors,saved$observed_y),
  data,saved$sampling_seed)
jsonlite::write_json(value,file.path(output_dir,"loo.json"),auto_unbox=TRUE,
  null="null",na="null",digits=16,pretty=TRUE)
