# Standalone R components. Coordinates are in degrees, spatial PC range in km.
# The input keys describe rows of the supplied object and must travel with it.
align_observations <- function(x, source_keys, target_keys) {
  if (NROW(x) != length(source_keys) || anyNA(source_keys) || anyDuplicated(source_keys))
    stop("Each source row needs a distinct observation key")
  i <- match(target_keys, source_keys)
  if (anyNA(i)) stop("Requested observation missing from source")
  if (is.null(dim(x))) x[i] else x[i,, drop=FALSE]
}

observation_projection <- function(object_keys, weights) {
  if (!length(weights) || length(object_keys) != length(weights) || anyNA(object_keys) ||
      any(!is.finite(weights)) || any(weights < 0)) stop("Invalid observation keys or weights")
  keys <- sort(unique(object_keys))
  index <- match(object_keys, keys)
  W <- Matrix::sparseMatrix(i=index, j=seq_along(index), x=weights,
                            dims=c(length(keys), length(index)))
  if (any(abs(Matrix::rowSums(W)-1) > 1e-10)) stop("Weights must sum to one per object")
  list(W=W, keys=keys, index=index, first=match(keys, object_keys))
}

project_spherical_points <- function(mesh, latitude, longitude) {
  if (!length(latitude) || length(latitude) != length(longitude) ||
      any(!is.finite(latitude)) || any(!is.finite(longitude)) || any(abs(latitude)>90))
    stop("Expected paired finite coordinates in degrees with latitude in [-90, 90]")
  lat <- latitude*pi/180
  lon <- longitude*pi/180
  A <- fmesher::fm_basis(mesh, loc=cbind(cos(lat)*cos(lon), cos(lat)*sin(lon), sin(lat)))
  if (any(abs(Matrix::rowSums(A)-1) > 1e-8)) stop("Incomplete spherical mesh projection")
  A
}

spherical_spde <- function(row_keys, latitude, longitude, mesh_globe, range_km,
                           range_probability, sigma, sigma_probability, point_role=NULL) {
  if (length(row_keys) != length(latitude) || anyNA(row_keys) ||
      any(!nzchar(trimws(row_keys))) || anyDuplicated(row_keys))
    stop("Each coordinate row needs a distinct key")
  mesh <- fmesher::fm_rcdt_2d_inla(globe=mesh_globe)
  spde <- INLA::inla.spde2.pcmatern(mesh, alpha=2, constr=TRUE,
    prior.range=c(range_km/6371.0088, range_probability), prior.sigma=c(sigma,sigma_probability))
  A <- project_spherical_points(mesh, latitude, longitude)
  rownames(A) <- as.character(row_keys)
  list(mesh=mesh, spde=spde, A=A,
       row_keys=row_keys, point_role=point_role, latitude=latitude, longitude=longitude,
       mesh_globe=mesh_globe)
}


# Independent deviations on the linear predictor. Rows follow the input design matrix.
family_predictor_basis <- function(family_root, design, columns, term=NULL, intercept=TRUE) {
  if(length(family_root) != nrow(design)) stop("Expected one family per design row")
  if(anyNA(family_root) || any(!nzchar(family_root))) stop("Family identity missing")
  families <- sort(unique(family_root))
  F <- length(families)
  Z <- Matrix::sparseMatrix(i=seq_along(family_root),j=match(family_root,families),x=1,
    dims=c(length(family_root),F))
  if(is.null(term)) return(list(families=families,
    Z=if(intercept) Z else NULL,D=NULL,H=NULL,term=NULL,codes=NULL))
  if(term$kind=="continuous") {
    parameter <- term$parameter
    col <- match(parameter,unlist(columns))
    X <- matrix(as.numeric(design[,col]),ncol=1)
    H <- matrix(1,1,1)
    codes <- NULL
  } else {
    codes <- vapply(term$index_variable_mapping,function(m) m$code_id,character(1))
    cols <- match(vapply(term$index_variable_mapping,function(m) m$parameter,character(1)),
      unlist(columns))
    X <- as.matrix(design[,cols,drop=FALSE])
    H <- stats::contr.helmert(length(codes))
    H <- sweep(H,2,sqrt(colSums(H^2)),"/")/sqrt(2)
  }
  D <- do.call(cbind,lapply(seq_len(F),function(f) (X %*% H)*as.numeric(Z[,f])))
  list(families=families,Z=if(intercept) Z else NULL,D=Matrix::Matrix(D,sparse=TRUE),H=H,
    term=term,codes=codes)
}

spherical_constraints <- function(spde) {
  constraints <- spde$f$extraconstr
  if (isTRUE(spde$f$constr)) constraints <- list(
    A=rbind(constraints$A, rep(1, spde$n.spde)), e=c(constraints$e, 0))
  if (is.null(constraints)) stop("Mesh integration constraint unavailable")
  constraints
}

# The two covariance functions return blocks of rows in the same order as X.
# Compare R K R minus its isotropic part, R projecting off intercept and design.
.relationship_geometry <- function(X, phylogeny, space, block_size=128L) {
  n <- nrow(X)
  if (!n || any(!is.finite(X))) stop("Need a nonempty finite observation design")
  q <- qr(cbind(1, X))
  U <- qr.Q(q)[, seq_len(q$rank), drop=FALSE]
  df <- n-q$rank
  result <- list(units=n, fixed_rank=q$rank, residual_dimensions=df,
                 cosine=NA_real_, reason=NULL)
  if (df<2) {
    result$reason <- "insufficient_residual_dimensions"
    return(result)
  }
  starts <- seq.int(1L, n, by=block_size)
  subsets <- lapply(starts, function(i) i:min(n,i+block_size-1L))
  # First pass: compute K U and the trace, without storing two dense kernels.
  prepare <- function(kernel) {
    KU <- matrix(0, n, q$rank)
    trace <- norm2 <- 0
    for (i in subsets) {
      K <- kernel(i)
      if (nrow(K)!=length(i) || ncol(K)!=n || any(!is.finite(K)))
        stop("Invalid covariance block")
      KU[i,] <- K %*% U
      trace <- trace + sum(K[cbind(seq_along(i),i)])
      norm2 <- norm2 + sum(K*K)
    }
    scale <- (trace-sum(U*KU))/df
    H <- KU - U %*% crossprod(U,KU)/2
    residual <- function(i) {
      K <- kernel(i) - tcrossprod(H[i,,drop=FALSE],U) - tcrossprod(U[i,,drop=FALSE],H)
      K <- K + scale * tcrossprod(U[i,,drop=FALSE],U)
      idx <- cbind(seq_along(i),i)
      K[idx] <- K[idx] - scale
      K
    }
    list(norm=sqrt(norm2), residual=residual)
  }
  tree <- prepare(phylogeny)
  field <- prepare(space)
  tt <- ff <- tf <- 0
  for (i in subsets) {
    t <- tree$residual(i)
    f <- field$residual(i)
    tt <- tt + sum(t*t)
    ff <- ff + sum(f*f)
    tf <- tf + sum(t*f)
  }
  fraction <- function(a, b) if (b>0) sqrt(a)/b else 0
  result$relative_norm <- c(phylogeny=fraction(tt, tree$norm), space=fraction(ff, field$norm))
  absent <- names(which(result$relative_norm <= 100*n*.Machine$double.eps))
  if (length(absent)) {
    result$reason <- "no_distinct_covariance_pattern"
    result$absorbed <- absent
  } else result$cosine <- max(-1, min(1, tf/sqrt(tt)/sqrt(ff)))
  result
}

# Sparse solves shared by position-level checks and aggregated model geometry.
.spherical_kernel <- function(spde, A, range_km, sigma) {
  if (length(range_km)!=1L || !is.finite(range_km) || range_km<=0)
    stop("Supply one positive range in km")
  if (length(sigma)!=1L || !is.finite(sigma) || sigma<=0)
    stop("Supply one positive field SD")
  Q <- INLA::inla.spde2.precision(spde, theta=log(c(range_km/6371.0088,sigma)))
  C <- as.matrix(spherical_constraints(spde)$A)
  factor <- Matrix::Cholesky(Matrix::forceSymmetric(Q), LDL=FALSE)
  inverse <- function(v) as.matrix(Matrix::solve(factor, v, system="A"))
  W <- inverse(t(C))
  # Conditional covariance Q^-1 - W (C W)^-1 W', projected to the actual sites.
  AW <- as.matrix(A %*% W)
  constrained <- AW %*% solve(C %*% W)
  function(i) {
    VA <- inverse(Matrix::t(A[i,,drop=FALSE]))
    t(as.matrix(A %*% VA)) - tcrossprod(constrained[i,,drop=FALSE],AW)
  }
}

# Conditional at specified parameters. Diagnostics follow the supplied points,
# including repeated locations, before aggregation to observation units.
spherical_diagnostics <- function(spatial, range_km, sigma, pairs=NULL) {
  keys <- spatial$row_keys
  n <- length(keys)
  if (!n || length(spatial$latitude)!=n || length(spatial$longitude)!=n ||
      !identical(rownames(spatial$A), as.character(keys)) || anyNA(keys) || anyDuplicated(keys))
    stop("Expected the keyed coordinates and projection from spherical_spde")
  expected <- project_spherical_points(spatial$mesh, spatial$latitude, spatial$longitude)
  if (!identical(dim(expected),dim(spatial$A)) || max(abs(expected-spatial$A)) > 1e-10)
    stop("Projection rows disagree with the supplied coordinates")
  if (is.null(pairs)) {
    ij <- if(n>1) t(utils::combn(n,2)) else matrix(integer(),0,2)
  } else {
    pairs <- as.matrix(pairs)
    if(ncol(pairs)!=2L) stop("Supply two columns of position keys")
    ij <- matrix(match(pairs,keys), ncol=2L)
    if(anyNA(ij)) stop("Unknown position key")
  }
  kernel <- .spherical_kernel(spatial$spde, spatial$A, range_km, sigma)
  variance <- numeric(n)
  covariance <- numeric(nrow(ij))
  from <- ij[,1]
  to <- ij[,2]
  for (first in seq.int(1L,n,by=128L)) {
    i <- first:min(n,first+127L)
    K <- kernel(i)
    variance[i] <- K[cbind(seq_along(i),i)]
    use <- which(from>=first & from<=max(i))
    covariance[use] <- K[cbind(from[use]-first+1L,to[use])]
  }
  if(any(!is.finite(variance)) || any(variance<=0) || any(!is.finite(covariance)))
    stop("Invalid conditional field covariance")
  lat <- spatial$latitude*pi/180
  lon <- spatial$longitude*pi/180
  h <- sin((lat[from]-lat[to])/2)^2 +
       cos(lat[from])*cos(lat[to])*sin((lon[from]-lon[to])/2)^2
  distance <- 2*6371.0088*asin(sqrt(pmin(h,1)))
  list(mesh_globe=spatial$mesh_globe, nodes=ncol(spatial$A), range_km=range_km,
       sigma=sigma, point_role=spatial$point_role,
       sites=data.frame(row_key=keys, latitude=spatial$latitude,
                        longitude=spatial$longitude, variance=variance),
       pairs=data.frame(from=keys[from], to=keys[to], distance_km=distance,
                        covariance=covariance,
                        correlation=covariance/sqrt(variance[from]*variance[to])))
}

# Geometry conditional on one proposed range of the actual constrained mesh.
# No outcome values, hyperparameter estimation or component selection is involved.
relationship_alignment <- function(input, range_km) {
  z <- input
  keys <- rownames(z$X)
  A <- z$spatial$language_A
  B <- z$B
  if (is.null(keys) || anyNA(keys) || anyDuplicated(keys) || is.null(A) || is.null(B) ||
      !identical(rownames(B), keys) || !identical(rownames(A), keys))
    stop("Match tree, language location projection and design by observation key")
  spatial_rows <- .spherical_kernel(z$spatial$spde, A, range_km, 1)
  branch_rows <- function(i) as.matrix(Matrix::tcrossprod(B[i,,drop=FALSE], B))
  out <- .relationship_geometry(z$X, branch_rows, spatial_rows)
  out$range_km <- range_km
  out$point_role <- z$spatial$point_role
  out$interpretation <- "conditional_covariance_geometry"
  out
}
