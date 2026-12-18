# Independent CLDF join. The identity ledger is given, not reconstructed from linguistic labels.
args <- commandArgs(TRUE)
raw_rows <- function(db, table, id, code) {
  files <- Sys.glob(file.path(args[1],"databases",db,"original","snapshot-*","upstream","cldf",paste0(table,".csv")))
  stopifnot(length(files)==1)
  x <- read.csv(files, check.names=FALSE, colClasses="character", na.strings="", fileEncoding="UTF-8")
  x <- x[x[[id]]==code & !is.na(x[[id]]) & !is.na(x$Code_ID) & !endsWith(x$Code_ID,"-NA"),]
  x
}
g <- raw_rows("grambank","values","Parameter_ID","GB043")
e <- raw_rows("dplace","data","Var_ID","EA076")
links <- read.csv(file.path(args[2],"frame.csv"),colClasses="character")
pairs <- read.csv(file.path(args[2],"pairs.csv"),colClasses="character")
stopifnot(!anyDuplicated(g$Language_ID),!anyDuplicated(e$Soc_ID),!anyDuplicated(links$s))
a <- merge(links,g[,c("ID","Language_ID","Code_ID")],by.x="l",by.y="Language_ID")
b <- merge(a,e[,c("ID","Soc_ID","Code_ID")],by.x="s",by.y="Soc_ID")
j <- match(b$s,pairs$society)
stopifnot(length(j)==nrow(pairs), !anyNA(j), all(b$l==pairs$language[j]),
          all(b$ID.x==pairs$gb_id[j]),all(b$ID.y==pairs$ea_id[j]),
          all(b$Code_ID.x==pairs$gb[j]),all(b$Code_ID.y==pairs$ea[j]))
w <- as.numeric(pairs$weight[j])
stopifnot(max(abs(tapply(w,b$l,sum)-1))<1e-12)
write.csv(table(b$Code_ID.x,b$Code_ID.y),file.path(args[2],"independent_cells.csv"),row.names=FALSE)
cat(R.version.string,"\n",nrow(b),"pairs,",length(unique(b$l)),"languages, all IDs and codes agree\n")
