# Dependence structures

## Phylogeny, space and observation mapping

In Python, `research_methods.dependence.phylogeny.bm_branch_basis(paths, depths, frame)` constructs a Brownian-motion basis from supplied tree paths and depths. In the same module, `foundation_bm_branch_basis(phylogeny, frame)` uses saved phylogenetic data. Both retain the fixed global root and original branch lengths with unit marginal variance normalization.

For R, source the packaged `dependence/components.R`. Inside Grammosaic use `source(Sys.getenv("RESEARCH_METHODS_R"))`.

- `spherical_spde(row_keys, latitude, longitude, mesh_globe, range_km, range_probability, sigma, sigma_probability, point_role=NULL)` takes coordinates in degrees and a distance prior in kilometres. It returns the mesh, SPDE, sparse projection matrix, original row keys and supplied coordinate role. Multiple observations may share a location. Use `project_spherical_points(mesh, latitude, longitude)` to reuse a mesh.
- `align_observations(B, source_keys, target_keys)` reorders or repeats rows of a saved basis. Keep its key table with the Matrix Market file, which stores matrix entries without observation identities.
- `observation_projection(object_keys, weights)` maps contribution rows to observations. It returns a sparse weight matrix, sorted object keys, the object index for each row and the first row for each object. Use it when the design calls for aggregation with those weights.

## Method references

A Brownian tree model relates covariance to shared branch history. Global-root scaling, grafting and unit marginal variance in the supplied basis are implementation decisions. [Felsenstein (1985)](https://doi.org/10.1086/284325), [Freckleton (2012)](https://doi.org/10.1111/j.2041-210X.2012.00220.x).

The SPDE links a Matérn field to a sparse mesh representation. PC priors calibrate range and scale by tail probabilities. Mesh resolution, locations and numerical thresholds must be documented for the fitted study. [Lindgren, Rue & Lindström (2011)](https://doi.org/10.1111/j.1467-9868.2011.00777.x), [Simpson et al. (2017)](https://doi.org/10.1214/16-STS576), [Fuglstad et al. (2019)](https://doi.org/10.1080/01621459.2017.1415907).
