args <- commandArgs(TRUE)
source(args[1]); source(args[2]); source(file.path(dirname(args[2]),"prior.R"))

# Integrate family deviations out before fitting the two fixed coefficients analytically.
d <- read_regression_input(args[3])
x <- d$X[,"beta:x"]
Z <- model.matrix(~ factor(rep(1:8,each=5))-1)
V <- diag(40)+.7^2*tcrossprod(Z)+.5^2*tcrossprod(x*Z)
P <- diag(2)/1.1^2
post <- solve(P+t(d$X)%*%solve(V,d$X))
expected <- post %*% (P%*%c(.5,.5)+t(d$X)%*%solve(V,d$y))
prior <- regression_prior_draws(d,5000L,729L)
prior_cov <- V-diag(40)+d$X%*%d$covariance%*%t(d$X)
stopifnot(max(abs(cov(prior$eta)-prior_cov))<.1*max(diag(prior_cov)),
          identical(prior$origin,"prior"), all(prior$sigma==1))
fit <- fit_regression_input(d)
mean <- fit$prior_mean + fit$coefficient_transform %*% fit$fit$summary.random$coef_id$mean
cat("Gaussian independent and fitted means",expected,mean,"\n")
stopifnot(max(abs(expected-mean))<.001,
          identical(fit$random_components,c("family_intercept","family_slope")))
joint <- regression_joint_draws(fit,128L,7L)
stopifnot(identical(dim(joint$beta), c(128L,2L)),all(joint$sigma==1),
          identical(dim(joint$family_slope),c(128L,8L)))
changed <- d$X
changed[,"beta:x"] <- x+1
shift <- regression_profile_eta(joint,changed)-joint$eta
stopifnot(max(abs(shift-joint$beta[,"beta:x"]-joint$family_slope%*%t(Z)))<1e-10)
stopifnot(inherits(try(regression_profile_eta(joint,changed[40:1,]),silent=TRUE),"try-error"))
s <- regression_responses(joint, list(change=changed,current=NULL), reference="current")
stopifnot(abs(s$differences$median-median(rowMeans(shift)))<1e-12)

# Same likelihood and priors via independent numerical optimization.
d <- read_regression_input(args[4])
loss <- function(b) {
  p <- plogis(d$X%*%b)
  -sum(dbinom(d$y,1,p,log=TRUE))-sum(dnorm(b,.5,1.1,log=TRUE))
}
mode <- optim(c(0,0),loss,method="BFGS",control=list(reltol=1e-12))$par
fit <- fit_regression_input(d)
estimated <- fit$prior_mean + fit$coefficient_transform %*% fit$fit$summary.random$coef_id$mode
cat("Bernoulli joint MAP and transformed marginal modes",mode,estimated,"\n")
stopifnot(max(abs(mode-estimated))<.1,!length(fit$random_components))
# Independent normalized quadrature, now targeting the same posterior means.
centres <- seq(-6,7,by=.025)
a <- outer(centres,centres,function(a,b) dnorm(a,.5,1.1,log=TRUE)+dnorm(b,.5,1.1,log=TRUE))
for(value in unique(d$X[,2])) {
  y <- d$y[d$X[,2]==value]
  a <- a + dbinom(sum(y),length(y),plogis(outer(centres,centres*value,"+")),log=TRUE)
}
mass <- exp(a-max(a))
expected <- as.vector(c(sum(rowSums(mass)*centres),sum(colSums(mass)*centres))/sum(mass))
means <- fit$prior_mean+fit$coefficient_transform%*%fit$fit$summary.random$coef_id$mean
cat("Bernoulli integrated and fitted posterior means",expected,means,"\n")
stopifnot(max(abs(expected-means))<.04)

# Known cut points and coefficient. This also tests the sign of the link.
d <- read_regression_input(args[5])
fit <- fit_regression_input(d)
j <- regression_joint_draws(fit,256L,33L)
cuts <- apply(j$thresholds,2,median)
cat("Ordinal thresholds",cuts,"slope",median(j$beta),"\n")
stopifnot(max(abs(cuts-c(-.7,1.2)))<.15,abs(median(j$beta)-.65)<.1,
          all(j$thresholds[,1]<j$thresholds[,2]))
for(x in -1:1) {
  X <- d$X
  X[,1] <- x
  p <- regression_responses(j,list(profile=X))$estimates$median
  wanted <- diff(c(0,plogis(c(-.7,1.2)-.65*x),1))
  stopifnot(max(abs(p-wanted))<.035)
}

# Fixed internal coordinates are absent from INLA's random hyperparameter draws.
d$likelihood_hyper <- list(theta2=list(initial=log(1.9),fixed=TRUE),
                           theta1=list(initial=-.7,fixed=TRUE))
prior <- regression_prior_draws(d,5L,13L)
fixed <- regression_joint_draws(fit_regression_input(d),128L,17L)
for (draws in list(prior,fixed)) {
  stopifnot(all(draws$thresholds[,1]==-.7),
            max(abs(draws$thresholds[,2]-1.2))<1e-12)
}
stopifnot(abs(median(fixed$beta)-.65)<.1)
d <- read_regression_input(args[3])
d$likelihood_hyper <- list(theta1=list(fixed=TRUE,initial=-2*log(.4)))
prior <- regression_prior_draws(d,5L,13L)
fixed <- regression_joint_draws(fit_regression_input(d),128L,17L)
stopifnot(all(abs(prior$sigma-.4)<1e-12),all(abs(fixed$sigma-.4)<1e-12))
