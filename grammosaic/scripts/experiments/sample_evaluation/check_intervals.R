# No application or statistical package code. Input files contain the per-society draws.
root <- commandArgs(TRUE)[1]
results <- read.csv(file.path(root,"replications.csv"))
obs <- read.csv(file.path(root,"draws.csv"), colClasses=c("character","integer","character","integer","integer","integer"))
byTrial <- split(obs,obs$key)
verify <- function(key,method) {
  item <- byTrial[[key]]
  one <- function(set) {
    if (method=="weighted") {
      # Empirical stratum masses and within-cell response means both vary.
      obs <- !is.na(set$y)
      rate <- ave(as.numeric(obs),set$x,FUN=mean)
      mu <- ave(set$y,set$x,FUN=function(y) mean(y,na.rm=TRUE))
      estimated <- mu + ifelse(obs,(set$y-mu)/rate,0)
    } else {
      set <- set[!is.na(set$y),]
      estimated <- set$y
    }
    q <- mean(estimated)
    u <- tapply((estimated-q)/nrow(set),set$cluster,sum)
    k <- length(u)
    c(q,k/(k-1)*sum(u^2),k-1)
  }
  parts <- vapply(split(item,item$m),one,numeric(3))
  m <- ncol(parts)
  df <- min(parts[3,])
  q <- mean(parts[1,])
  v <- mean(parts[2,])
  if (m>1) {
    added <- (1+1/m)*var(parts[1,])
    v <- v+added
    share <- added/v
    observed <- (df+1)/(df+3)*df*(1-share)
    df <- 1/(share^2/(m-1)+1/observed)
  }
  q+c(0,-1,1)*sqrt(v)*qt(.975,df)
}
stopifnot(setequal(names(byTrial),results$key))
estimated <- t(mapply(verify,results$key,results$method))
err <- abs(estimated-as.matrix(results[c("point","lo","hi")]))
print(table(results$method))
print(apply(err,2,max))
stopifnot(max(err[,1])<1e-12,max(err[,2:3])<1e-9)
