# Independent family deviations; Helmert basis enforces the global K category sum zero.
family_design <- function(prepared) {
  config <- prepared$metadata$specification$family_heterogeneity
  if(is.null(config)) return(NULL)
  data <- prepared$data
  if(anyNA(data$family_root) || any(!nzchar(data$family_root))) stop("Family identity missing")
  families <- sort(unique(data$family_root))
  F <- length(families)
  Z <- Matrix::sparseMatrix(i=seq_len(nrow(data)),j=match(data$family_root,families),x=1,
    dims=c(nrow(data),F))
  term <- if(is.null(config$coefficient)) NULL else Filter(function(t)
    t$variable_id==config$coefficient$focal_variable_id,prepared$metadata$terms)[[1]]
  if(is.null(term)) return(list(config=config,families=families,
    Z=if(is.null(config$intercept_prior)) NULL else Z,D=NULL,H=NULL,term=NULL,codes=NULL))
  if(term$kind=="continuous") {
    parameter <- term$parameter
    col <- match(parameter,unlist(prepared$metadata$design$columns))
    X <- matrix(as.numeric(prepared$design[,col]),ncol=1)
    H <- matrix(1,1,1)
    codes <- NULL
  } else {
    codes <- vapply(term$index_variable_mapping,function(m) m$code_id,character(1))
    cols <- match(vapply(term$index_variable_mapping,function(m) m$parameter,character(1)),
      unlist(prepared$metadata$design$columns))
    X <- as.matrix(prepared$design[,cols,drop=FALSE])
    H <- stats::contr.helmert(length(codes))
    H <- sweep(H,2,sqrt(colSums(H^2)),"/")/sqrt(2)
  }
  D <- do.call(cbind,lapply(seq_len(F),function(f) (X %*% H)*as.numeric(Z[,f])))
  list(config=config,families=families,Z=if(is.null(config$intercept_prior)) NULL else Z,D=Matrix::Matrix(D,sparse=TRUE),H=H,
    term=term,codes=codes)
}
family_stack <- function(prepared) {
  d <- family_design(prepared)
  if(is.null(d)) return(list(A=list(),effects=list()))
  W <- language_projection(prepared$data)$W
  list(A=c(if(!is.null(d$Z)) list(W %*% d$Z),if(!is.null(d$D)) list(W %*% d$D)),
    effects=c(if(!is.null(d$Z)) list(data.frame(family_intercept=seq_len(ncol(d$Z)))),
      if(!is.null(d$D)) list(data.frame(family_coefficient=seq_len(ncol(d$D))))))
}
family_formula <- function(metadata) {
  config <- metadata$specification$family_heterogeneity
  if(is.null(config)) return(character())
  vapply(c(if(!is.null(config$intercept_prior)) "intercept",if(!is.null(config$coefficient)) "coefficient"),function(kind) {
    prior <- if(kind=="intercept") config$intercept_prior else config$coefficient$prior
    sprintf("f(family_%s,model='iid',constr=FALSE,hyper=list(prec=list(prior='pc.prec',param=c(%.17g,%.17g))))",
      kind,prior$sigma,prior$probability)
  },character(1))
}
family_prior <- function(prepared,draws) {
  d <- family_design(prepared)
  if(is.null(d)) return(NULL)
  sigma <- function(p) stats::rexp(draws,-log(p$probability)/p$sigma)
  eta <- matrix(0,draws,nrow(prepared$data))
  hyper <- matrix(numeric(),draws,0)
  for(kind in c("intercept","coefficient")) {
    design <- if(kind=="intercept") d$Z else d$D
    if(is.null(design)) next
    prior <- if(kind=="intercept") d$config$intercept_prior else d$config$coefficient$prior
    sd <- sigma(prior)
    for(i in seq_len(draws)) eta[i,] <- eta[i,] + as.numeric(design %*% stats::rnorm(ncol(design),sd=sd[i]))
    hyper <- cbind(hyper,sd);colnames(hyper)[ncol(hyper)] <- paste0("family_",kind,"_sigma")
  }
  list(eta=eta,hyper=hyper)
}
family_summary <- function(d,posterior,prepared,fit,summary_marginal) {
  if(is.null(d)) return(NULL)
  intercept_sigma <- if(!is.null(d$Z)) summary_marginal(
    fit$internal.marginals.hyperpar[["Log precision for family_intercept"]],function(theta) exp(-theta/2))
  coefficient_sigma <- if(!is.null(d$D)) summary_marginal(
    fit$internal.marginals.hyperpar[["Log precision for family_coefficient"]],function(theta) exp(-theta/2))
  support <- list()
  for(f in seq_along(d$families)) {
    family <- d$families[f]
    rows <- which(prepared$data$family_root==family)
    counts <- weighted <- if(is.null(d$codes)) NULL else list()
    if(!is.null(d$codes)) for(k in seq_along(d$codes)) {
      col <- match(d$term$index_variable_mapping[[k]]$parameter,unlist(prepared$metadata$design$columns))
      weighted[[d$codes[k]]] <- sum(prepared$data$weight[rows]*as.numeric(prepared$design[rows,col]))
      counts[[d$codes[k]]] <- length(unique(prepared$data$language_object_key[rows[prepared$design[rows,col]>0]]))
    }
    decomposition <- prepared$metadata$design$family_decomposition
    if(!is.null(decomposition) && !is.null(d$term)) {
      values <- do.call(rbind,lapply(decomposition$language_values,unlist))
      language_index <- match(prepared$data$language_object_key,unlist(decomposition$language_keys))
      if(!is.null(d$codes)) for(k in seq_along(d$codes)) {
        p <- values[language_index[rows],k]
        weighted[[d$codes[k]]] <- sum(prepared$data$weight[rows]*p)
        counts[[d$codes[k]]] <- length(unique(prepared$data$language_object_key[rows[p>0]]))
      }
    }
    limits <- if(is.null(d$term)) c(NA_real_,NA_real_) else if(is.null(d$codes)) {
      col <- match(d$term$parameter,unlist(prepared$metadata$design$columns))
      x <- if(is.null(decomposition)) as.numeric(prepared$design[rows,col]) else values[language_index[rows],1]
      range(x*d$term$resolved_scale$amount+d$term$resolved_scale$reference)
    } else c(NULL,NULL)
    support[[f]] <- list(family_root=family,languages=length(unique(prepared$data$language_object_key[rows])),
      contributions=length(rows),category_languages=counts,category_support=weighted,continuous_min=limits[1],continuous_max=limits[2])
  }
  list(focal_variable_id=if(is.null(d$config$coefficient)) NULL else d$config$coefficient$focal_variable_id,
    kind=if(is.null(d$term)) NULL else if(is.null(d$codes)) "continuous" else "categorical",codes=as.list(d$codes),
    intercept_sigma=intercept_sigma,coefficient_sigma=coefficient_sigma,support=support)
}
