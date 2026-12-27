# Deliver a research-methods response summary as original tables and native workbench views.
regression_diagnostic <- function(result, filename) {
  status <- result$solver_status
  signal <- result$numerics
  message <- switch(status,
    failed="模型求解失败，无法据此给出估计或区间。",
    unknown=if (length(signal$mode_reports))
        "求解器给出的状态相互矛盾，估计和区间有待复核。"
      else "未取得完整的求解状态，估计和区间有待复核。",
    warning=if (signal$mode_status!=0)
        paste0("求解器返回非零状态码 ",signal$mode_status,"，估计和区间有待复核。")
      else "求解或抽样时出现警告，估计和区间有待复核。",
    ok="求解完成，未报告数值警告。",
    not_applicable="仅按先验模拟，未用观测结果拟合。",
    stop("Use a response summary with its solver status."))
  severity <- switch(status,failed="error",unknown="warning",warning="warning","note")
  list(affects="calculation", severity=severity, message=message, source=list(file=filename))
}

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
  diagnostic_file <- paste0(prefix,"-diagnostics.json")
  diagnostic_path <- file.path(directory,diagnostic_file)
  if(any(file.exists(c(manifest_file,diagnostic_path)))) stop("Choose another output name")
  observed <- regression_diagnostic(result,diagnostic_file)
  # Keep the solver's exact messages and the input identity once per fit.
  metadata <- result[c("solver_status","numerics","input_sha256","seed","draws",
                       "origin","languages","outcome","reference","aggregation","random_components")]
  if (!is.null(metadata$numerics))
    metadata$numerics$warnings <- as.list(unname(metadata$numerics$warnings))
  metadata$random_components <- as.list(unname(result$random_components))
  jsonlite::write_json(metadata,diagnostic_path,auto_unbox=TRUE,null="null",na="null",digits=NA)
  if (result$solver_status=="failed") {
    item <- list(key="fit",label=title,kind="diagnostic",source=observed$source,
                 point_status="not_estimable",interval_status="unavailable",
                 diagnostics=list(observed),references=sources)
    save_results(manifest_file,paste0(title,"（求解失败）"),list(item))
    return(invisible(c(diagnostic_file,basename(manifest_file))))
  }
  check <- switch(result$solver_status,
                  warning="（计算警告，待复核）",unknown="（求解状态待复核）",
                  not_applicable="（先验模拟）","")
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
    data$solver_status <- result$solver_status
    data$diagnostics <- diagnostic_file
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
      chart$y_label <- paste0(display, "，", metric)
    }
    manifest <- list(title=paste0(title, if (difference) "的情景差异" else "的预测水平",check),
      primary=difference || is.null(result$differences), chart=chart,
      description=paste0(observed$message,"按样本中 ",result$languages," 种语言等权汇总。",context,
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
        diagnostics=list(observed),references=sources,
        relations=list(list(role="figure",source=list(file=view))))
    }
    write.csv(data,paths[1],row.names=FALSE,fileEncoding="UTF-8")
    jsonlite::write_json(manifest,paths[2],auto_unbox=TRUE)
    c(csv,view)
  }
  written <- c(write_one(result$estimates,FALSE),
               if (!is.null(result$differences) && nrow(result$differences)>0L)
                  write_one(result$differences,TRUE))
  save_results(manifest_file,title,details)
  invisible(c(written,diagnostic_file,basename(manifest_file)))
}
