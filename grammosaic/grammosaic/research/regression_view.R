# Deliver a research-methods response summary as original tables and native workbench views.
write_regression_views <- function(result, title, prefix="regression", directory="outputs",
                                   component_labels=NULL) {
  y <- result$outcome
  if (!nzchar(title) || !grepl("^[[:alnum:]_-]+$", prefix))
    stop("Provide a title and a plain output filename prefix")
  dir.create(directory, recursive=TRUE, showWarnings=FALSE)
  details <- list()
  components <- result$random_components
  names_cn <- c(phylogeny="共同祖先",space="地理相关性",
                family_intercept="语系间的基准差异",family_slope="比较效应随语系而变化")
  context <- if (length(components))
    paste0("计算时考虑了",paste(names_cn[components],collapse="、"),"。") else ""
  prior <- identical(result$origin,"prior")
  origin <- if(prior) "先验" else "后验"
  refs <- c(if(!prior) "inla", if(y$family=="ordinal") "ordinal-logit",
            if("phylogeny" %in% components) "phylogenetic-bm",
            if("space" %in% components) c("spde","matern-prior"))
  sources <- if (length(refs)) unname(jsonlite::read_json(Sys.getenv("RESEARCH_REFERENCES"))[refs]) else list()
  if(!exists("save_results",mode="function")) source(Sys.getenv("RESEARCH_RESULTS_R"),local=TRUE)
  manifest_file <- file.path(directory,paste0(prefix,".science.json"))
  if(file.exists(manifest_file)) stop("Choose another output name")
  write_one <- function(data, difference) {
    stem <- paste(prefix, if (difference) "difference" else "response", sep="-")
    csv <- paste0(stem, ".csv")
    view <- paste0(stem, ".view.json")
    paths <- file.path(directory, c(csv,view))
    if (any(file.exists(paths))) stop("Use a new prefix for a distinct result")
    scale <- if (y$family=="gaussian") y$unit else if (difference) "百分点" else "%"
    metric <- if (y$family=="gaussian") "条件均值" else if (y$family=="ordinal") "等级概率" else "事件概率"
    metric <- paste0(metric, if (difference) "差" else "", "（",scale,"）")
    if (y$family!="gaussian") data[c("median","lower","upper")] <- 100*data[c("median","lower","upper")]
    data$outcome_id <- y$variable_id
    data$family <- y$family
    data$quantity <- metric
    data$languages <- result$languages
    data$reference <- if (difference) result$reference else ""
    data[[if(prior) "prior_draws" else "posterior_draws"]] <- result$draws
    data$draw_origin <- result$origin
    data$interval_mass <- 0.95
    chart <- list(kind="point_interval", source=list(artifact_name=csv), x="profile",
                  x_label="预测情景", y="median", lower="lower", upper="upper", y_label=metric)
    components <- unique(data$outcome_component)
    display <- components
    if (!is.null(component_labels)) {
      mapped <- unname(unlist(component_labels[components]))
      if (length(mapped)!=length(components) || anyNA(mapped) || any(!nzchar(mapped)))
        stop("Supply a display label for every outcome component")
      display <- mapped
    }
    if (length(components)>1L) {
      chart$group <- "outcome_component"
      chart$group_labels <- as.list(setNames(display, components))
      chart$group_order <- as.list(components)
      chart$color_namespace <- y$variable_id
    } else if (y$family=="bernoulli") {
      chart$y_label <- paste0(display, " · ", metric)
    }
    manifest <- list(title=paste0(title, if (difference) " · 情景差异" else " · 预测水平"),
      primary=difference || is.null(result$differences), chart=chart,
      description=paste0("按样本中 ",result$languages," 种语言等权汇总。",context,
        if (difference) paste0("各情景减去「",result$reference,"」。") else "",
        "点为",origin,"中位数，线为 95% 等尾区间。"))
    for(i in seq_len(nrow(data))) {
      name <- paste0(data$profile[i], if (difference) paste0(" 减去 ",result$reference) else "")
      category <- display[match(data$outcome_component[i],components)]
      if (y$family!="gaussian") name <- paste(name,category)
      details[[length(details)+1L]] <<- list(
        key=jsonlite::toJSON(list(difference,data$profile[i],data$outcome_component[i]),
                          auto_unbox=TRUE) |> as.character(),
        label=name, kind=if(difference) "contrast" else "prediction",
        unit=metric, target=title, contrast=name,
        source=list(file=csv, rows=i-1L),
        fields=list(point="median",lower="lower",upper="upper",unit_count="languages"),
        scope=paste0("按样本中 ",result$languages," 种语言等权汇总。",context),
        method=paste0("取",origin,"抽样中位数。"),interval_method=paste0("95% ",origin,"等尾区间。"),
        references=sources,relations=list(list(role="figure",source=list(file=view))))
    }
    write.csv(data,paths[1],row.names=FALSE,fileEncoding="UTF-8")
    jsonlite::write_json(manifest,paths[2],auto_unbox=TRUE)
    c(csv,view)
  }
  written <- c(write_one(result$estimates,FALSE),
               if (!is.null(result$differences) && nrow(result$differences)>0L)
                  write_one(result$differences,TRUE))
  save_results(manifest_file,title,details)
  invisible(c(written,basename(manifest_file)))
}
