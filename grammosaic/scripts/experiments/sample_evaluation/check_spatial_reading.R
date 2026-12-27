# 从仓库根目录运行。用三种语言检验实际球面投影及读件，估计值为受控输入。
methods <- "research-methods/src/research_methods"
source(file.path(methods,"dependence/components.R"))
source(file.path(methods,"models/bayesian_regression/regression_input.R"))
source(file.path(methods,"results.R"))
source("grammosaic/scripts/experiments/sample_evaluation/spatial_reading.R")

keys <- c("a","b","c")
frame <- tempfile(fileext=".json")
jsonlite::write_json(list(version="bayesian-regression-input-v1",
  design=list(language_keys=keys), contribution_keys=lapply(keys,list),
  weights=c(1,1,1), y=c(0,1,0),
  spatial=list(points=list(c(0,0),c(0,9),c(0,18)),settings=list(
    mesh_globe=3,range_km=2500,range_probability=.5,
    sigma=1.5,sigma_probability=.1,point_role="language"))), frame, auto_unbox=TRUE)
prepare <- function(z) function(v) {
  stopifnot(identical(names(z$y),v$sites$row_key), identical(names(v),c("sites","pairs")))
  data.frame(lo=c(-3,-1),median=c(1,3),hi=c(5,7),pred_a=52,pred_b=50)
}
run <- function(out) {
  dir.create(out)
  spatial_reading(frame,out,prepare,c(3,5),c(1000,2500),"测试","甲","乙","受控输入",
                  catalogue=file.path(methods,"method_references.json"))
}
out <- tempfile()
r <- run(out)
stopifnot(length(r$items[[1]]$references)==1,
          identical(r$items[[1]]$references[[1]]$url,
                    jsonlite::read_json(file.path(methods,"method_references.json"))$spde$url))
stopifnot(identical(vapply(r$items,function(x) x$key,""),
                    c("space-3-1000","space-5-1000","space-5-2500")),
          startsWith(r$items[[2]]$label,"固定尺度"),startsWith(r$items[[3]]$label,"改变尺度"),
          identical(unlist(r$items[[3]]$relations[[2]]$source$rows),4:5),
          identical(unlist(r$items[[3]]$relations[[1]]$source$rows),6:8))
s <- read.csv(file.path(out,"summary.csv"))
stopifnot(all(s$median==2 & s$lo== -2 & s$hi==6),length(unique(s$variance))==3)
original <- spherical_diagnostics
for (drift in c("site","pair","interval")) {
  spherical_diagnostics <- function(g,r,sigma) {
    x <- original(g,r,sigma)
    if (r==2500 && drift=="site") x$sites$latitude[1] <- 1
    if (r==2500 && drift=="pair") x$pairs$to[1] <- "c"
    x
  }
  if (drift=="interval") prepare <- function(z) function(v)
    data.frame(lo=9,median=2,hi=3,pred_a=52,pred_b=50)
  rejected <- tempfile()
  stopifnot(inherits(try(run(rejected),silent=TRUE),"try-error"),
            !file.exists(file.path(rejected,"spatial.science.json")))
}
