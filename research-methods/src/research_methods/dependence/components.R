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
  if (length(row_keys) != length(latitude) || anyNA(row_keys) || anyDuplicated(row_keys))
    stop("Each coordinate row needs a distinct key")
  mesh <- fmesher::fm_rcdt_2d_inla(globe=mesh_globe)
  spde <- INLA::inla.spde2.pcmatern(mesh, alpha=2, constr=TRUE,
    prior.range=c(range_km/6371.0088, range_probability), prior.sigma=c(sigma,sigma_probability))
  list(mesh=mesh, spde=spde, A=project_spherical_points(mesh, latitude, longitude),
       row_keys=row_keys, point_role=point_role)
}
