# One Bernoulli inclusion observation per source-usable original language.
args <- commandArgs(trailingOnly=TRUE)
stopifnot(length(args)==3L,args[[1]] %in% c('fit','summarize'))
input_dir <- args[[2]]; output_dir <- args[[3]]
library(INLA); library(Matrix); library(fmesher); library(jsonlite)
runner_file <- sub('^--file=','',grep('^--file=',commandArgs(),value=TRUE)[[1]])
source(file.path(dirname(normalizePath(runner_file)), "../../../dependence/components.R"))
source(file.path(dirname(normalizePath(runner_file)),'inclusion_model.R'))
prepared <- inclusion_prepared(input_dir)
meta <- prepared$metadata
request <- fromJSON(file.path(output_dir,'request.json'),simplifyVector=FALSE)
data <- prepared$data; B <- prepared$B; A <- prepared$A_spatial
spde <- prepared$spde; stack <- prepared$stack
parameters <- meta$parameters
formula <- included ~ -1+alpha+Y+
 f(phylo,model='iid',constr=FALSE,hyper=list(prec=list(prior='pc.prec',
 param=c(parameters$phylogeny$sigma,parameters$phylogeny$probability))))+f(spatial,model=spde)
if (args[[1]]=='fit') {
warnings <- character(); started <- proc.time()[['elapsed']]
fit <- withCallingHandlers(inla(formula,family='binomial',data=inla.stack.data(stack),Ntrials=1,
 control.predictor=list(A=inla.stack.A(stack),compute=TRUE),
 control.fixed=list(mean=list(alpha=meta$priors$alpha$center,Y=meta$priors$Y$center),
 prec=list(alpha=1/meta$priors$alpha$sd^2,Y=1/meta$priors$Y$sd^2)),
 control.compute=list(config=TRUE),num.threads='1:1',verbose=FALSE),
 warning=function(w){warnings<<-c(warnings,conditionMessage(w));invokeRestart('muffleWarning')})
seconds <- proc.time()[['elapsed']]-started
saveRDS(fit,file.path(output_dir,'fit.rds'))
write_json(list(seconds=seconds,warnings=as.list(unique(warnings))),file.path(output_dir,'computation.json'),auto_unbox=TRUE)
} else {
 fit <- readRDS(file.path(output_dir,'fit.rds'))
 seconds <- unname(fit$cpu.used[['Total']]); warnings <- character()
 if (file.exists(file.path(output_dir,'computation.json'))) {
  computation <- fromJSON(file.path(output_dir,'computation.json')); seconds <- computation$seconds; warnings <- unlist(computation$warnings)
 }
}
stopifnot(isTRUE(fit$ok),fit$mode$mode.status==0)
summary <- function(marginal) {
 q <- inla.qmarginal(c(.025,.5,.975),marginal)
 list(mean=inla.emarginal(function(x)x,marginal),median=q[[2]],q025=q[[1]],q975=q[[3]])
}
spatial <- inla.spde2.result(fit,'spatial',spde,do.transf=TRUE)
idx <- inla.stack.index(stack,'estimation')$data
# INLA fitted summaries are probability-scale marginal summaries for Bernoulli.
p <- fit$summary.fitted.values[idx,,drop=FALSE]
stopifnot(nrow(p)==nrow(data), all(is.finite(p$mean)))
data$probability_mean <- p$mean
data$probability_median <- p[['0.5quant']]
data$probability_q025 <- p[['0.025quant']]
data$probability_q975 <- p[['0.975quant']]
data$phylogeny_effect_mean <- as.numeric(B%*%fit$summary.random$phylo$mean)
data$spatial_effect_mean <- as.numeric(A%*%fit$summary.random$spatial$mean)
write.csv(data,file.path(output_dir,'members.csv'),row.names=FALSE,na='')
groups <- function(keys) lapply(split(seq_len(nrow(data)),keys),function(i)
 list(languages=length(i),included=sum(data$included[i]),observed_rate=mean(data$included[i]),
 posterior_mean_probability=mean(data$probability_mean[i]),
 mean_phylogeny_logit=mean(data$phylogeny_effect_mean[i]),mean_spatial_logit=mean(data$spatial_effect_mean[i])))
out <- list(version='language-inclusion-result-v1',input_id=request$input_id,
 languages=nrow(data),included=sum(data$included),observed_rate=mean(data$included),
 alpha=summary(fit$marginals.fixed$alpha),Y_log_odds=summary(fit$marginals.fixed$Y),
 Y_OR=summary(inla.tmarginal(exp,fit$marginals.fixed$Y)),
 Y_probability_positive=1-inla.pmarginal(0,fit$marginals.fixed$Y),
 dependence=list(phylogeny_sigma=summary(inla.tmarginal(function(x)exp(-x/2),fit$internal.marginals.hyperpar[['Log precision for phylo']])),
 spatial_sigma=summary(inla.tmarginal(function(x)exp(x/2),spatial$marginals.log.variance.nominal[[1]])),
 spatial_range_km=summary(inla.tmarginal(function(x)x*6371.0088,spatial$marginals.range.nominal[[1]]))),
 by_Y=groups(data$y_code),by_family=groups(ifelse(is.na(data$family_root)|data$family_root=='','__unknown__',data$family_root)),
 field_mean_sd=list(phylogeny=sd(data$phylogeny_effect_mean),spatial=sd(data$spatial_effect_mean)),
 priors=meta$priors,parameters=parameters,fit_seconds=seconds,mode_status=fit$mode$mode.status,warnings=as.list(unique(warnings)),
 numerical_resources=list(mesh_vertices=prepared$mesh_vertices,BM_columns=ncol(B),point_role='language_adopted_point'),
 limits=list('Association within the selected source-usable Y population; not causal or randomized selection',
 'Adopted positions treated as known; uncertainty not propagated','No imputation or automatic selection weighting',
 'Field means and family averages have no joint intervals; not variance fractions or tests of no dependence',
 'Prior and posterior predictive checks and interval calibration not performed in this fit'),
 runtime=list(R=R.version.string,INLA=as.character(packageVersion('INLA'))))
write_json(out,file.path(output_dir,'result.json'),auto_unbox=TRUE,null='null',digits=16,pretty=TRUE)
cat('Inclusion fit complete:',seconds,'seconds\n')
