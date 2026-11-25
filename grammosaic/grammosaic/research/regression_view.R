# Deliver a research-methods response summary as original tables and native workbench views.
write_regression_views <- function(result, title, prefix="regression", directory="outputs",
                                   component_labels=NULL) {
  y <- result$outcome
  if (!nzchar(title) || !grepl("^[[:alnum:]_-]+$", prefix))
    stop("Provide a title and a plain output filename prefix")
  dir.create(directory, recursive=TRUE, showWarnings=FALSE)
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
    data$posterior_draws <- result$draws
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
      description=paste0("按样本中 ",result$languages," 门语言等权汇总，保留各语言的拟合效应。",
        if (difference) paste0("各情景减去「",result$reference,"」。") else "",
        "点为后验中位数，线为 95% 等尾可信区间。"))
    write.csv(data,paths[1],row.names=FALSE,fileEncoding="UTF-8")
    jsonlite::write_json(manifest,paths[2],auto_unbox=TRUE)
    c(csv,view)
  }
  invisible(c(write_one(result$estimates,FALSE),
              if (!is.null(result$differences)) write_one(result$differences,TRUE)))
}
