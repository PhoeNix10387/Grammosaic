# 一个冻结输入、一个估计函数。固定距离时加密网格，再沿用最细网格改变距离。
spatial_reading <- function(frame, out, prepare, meshes, ranges, target, focal,
                            reference, method, band=c(750,1250), sigma=1,
                            method_ids=character(),
                            catalogue=Sys.getenv("RESEARCH_REFERENCES")) {
  stopifnot(length(meshes)>0, length(ranges)>0, all(is.finite(c(meshes,ranges))),
            all(meshes>0 & meshes==floor(meshes)), all(diff(meshes)>0),
            all(ranges>0), !anyDuplicated(ranges), length(band)==2,
            all(is.finite(band)), band[1]>=0, band[1]<band[2],
            length(sigma)==1, is.finite(sigma), sigma>0)
  sources <- method_references("spde", method_ids, catalogue=catalogue)
  file <- function(name) file.path(out,name)
  if (length(list.files(out)) || !file.copy(frame,file("frame.json")))
    stop("请使用空的输出目录。")
  z <- read_regression_input(file("frame.json"))
  keys <- names(z$y)
  n <- length(keys)
  stopifnot(identical(z$spatial$point_role,"language"), n>1,
            identical(dim(z$W),c(n,n)), all(as.matrix(z$W)==diag(n)))
  sites <- data.frame(row_key=keys,latitude=z$spatial$latitude,longitude=z$spatial$longitude)
  settings <- jsonlite::read_json(file("frame.json"))$spatial$settings
  estimate <- prepare(z)
  cases <- list()
  for (m in meshes) {
    settings$mesh_globe <- m
    g <- do.call(spherical_spde,c(list(row_keys=keys, latitude=z$spatial$latitude,
                                       longitude=z$spatial$longitude),settings))
    for (r in if (m==max(meshes)) ranges else ranges[1]) {
      v <- spherical_diagnostics(g,r,sigma)
      stopifnot(identical(v$sites[names(sites)],sites), v$sigma==sigma,
                v$range_km==r, v$mesh_globe==m, identical(v$point_role,"language"))
      p <- v$pairs
      near <- which(p$distance_km>=band[1] & p$distance_km<=band[2])
      if (!length(near)) stop("指定距离内没有位置对。")
      pair_keys <- p[c("from","to","distance_km")]
      trials <- as.data.frame(estimate(v[c("sites","pairs")]))
      if (length(cases)) {
        stopifnot(identical(first_pairs,pair_keys), nrow(cases[[1]]$trials)==nrow(trials))
      } else first_pairs <- pair_keys
      cols <- c("lo","median","hi","pred_a","pred_b")
      stopifnot(nrow(trials)>0, all(is.finite(as.matrix(trials[cols]))),
                all(trials$lo<=trials$median & trials$median<=trials$hi),
                all(abs(as.matrix(trials[c("lo","hi")]))<=100),
                all(trials$pred_a>=0 & trials$pred_a<=100),
                all(trials$pred_b>=0 & trials$pred_b<=100))
      id <- paste(m,r,sep="-")
      stopifnot(is.null(cases[[id]]))
      cases[[id]] <- list(sites=v$sites, pairs=p[near,], trials=trials,
        summary=data.frame(mesh=m,nodes=v$nodes,range_km=r,sigma=sigma,
          variance=median(v$sites$variance), correlation=median(p$correlation[near]),
          as.list(colMeans(trials[cols]))))
    }
  }

  tables <- list()
  for (name in c("summary","sites","pairs","trials")) {
    blocks <- lapply(names(cases),function(id) data.frame(case=id,cases[[id]][[name]]))
    tables[[name]] <- do.call(rbind,blocks)
    write.csv(tables[[name]],file.path(out,paste0(name,".csv")),row.names=FALSE)
  }
  items <- lapply(seq_along(cases),function(i) {
    id <- names(cases)[i]
    x <- cases[[i]]
    s <- x$summary
    link <- function(name,note) {
      rows <- which(tables[[name]]$case==id)-1L
      list(role=name,note=note,source=list(file=paste0(name,".csv"),rows=rows))
    }
    resolution <- s$range_km==tables$summary$range_km[1]
    label <- sprintf("%s %g 公里，网格 %d",
                     if (resolution) "固定尺度" else "改变尺度至",s$range_km,s$mesh)
    caption <- sprintf(paste0("%d 种语言等权。网格含 %d 个节点。空间标准差固定为 %g，采用球面积分约束。",
                              "取实际位置方差中位数及 %g–%g 公里内同一组 %d 对位置的相关中位数。",
                              "预测沿用样本内语言效应，未做留出检验或超参数积分。"),
                       nrow(x$sites),s$nodes,s$sigma,band[1],band[2],nrow(x$pairs))
    list(key=paste0("space-",id),label=label,kind="estimate",unit="百分点",
         target=target,contrast=paste(focal,"减",reference),scope=caption,method=method,
         interval_method=sprintf("条件后验中位数与 95%% 等尾区间。分别平均 %d 次计算的中位数和端点。预测为后验均值。",
                                 nrow(x$trials)),
         source=list(file="summary.csv",rows=i-1L),
         fields=c(point="median",lower="lo",upper="hi",variance="variance",
                  correlation="correlation",pred_a="pred_a",pred_b="pred_b"),
         labels=list(variance="有效方差",correlation="相关系数",
                     pred_a=paste(focal,"预测（%）"),pred_b=paste(reference,"预测（%）")),
         point_status="reported",interval_status="reported",references=sources,
         relations=list(link("sites","位置与有效方差"),link("pairs","距离与相关"),
                        link("trials","各次计算"),list(role="input",note="冻结输入",
                        source=list(file="frame.json"))))
  })
  save_results(file.path(out,"spatial.science.json"),"空间近似与尺度假设",items)
}
