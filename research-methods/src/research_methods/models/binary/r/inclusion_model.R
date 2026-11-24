# The fitted inclusion model and its predictive checks use the same frozen projections.
inclusion_prepared <- function(input_dir) {
  meta <- jsonlite::fromJSON(file.path(input_dir,'input.json'),simplifyVector=FALSE)
  data <- read.csv(file.path(input_dir,'data.csv'),stringsAsFactors=FALSE)
  original <- readRDS(meta$numerical_resource_path)
  stopifnot(identical(original$metadata$specification$parameters,meta$parameters),
    nrow(data)==meta$languages,!anyDuplicated(data$language_object_key),
    all(data$included %in% c(0,1)),all(data$y %in% c(0,1)))
  B <- Matrix::readMM(file.path(input_dir,'phylogeny_basis.mtx'))
  stopifnot(nrow(B)==nrow(data),max(abs(Matrix::rowSums(B*B)-1))<1e-10)
  A <- project_spherical_points(original$mesh, data$latitude, data$longitude)
  spde <- original$spde
  fixed <- data.frame(alpha=1,Y=data$y)
  stack <- INLA::inla.stack(data=list(included=data$included),A=list(B,A,1),
    effects=list(data.frame(phylo=seq_len(ncol(B))),
      INLA::inla.spde.make.index('spatial',n.spde=spde$n.spde),fixed),
    tag='estimation',compress=FALSE,remove.unused=FALSE)
  list(metadata=meta,data=data,B=B,A_spatial=A,spde=spde,stack=stack,
    mesh_vertices=nrow(original$mesh$loc),
    design=as.matrix(fixed),backend=list(category_blocks=list(),fixed=list(
      list(column_index=0,prior=meta$priors$alpha),
      list(column_index=1,prior=meta$priors$Y))))
}
