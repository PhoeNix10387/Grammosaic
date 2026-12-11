# 空间范围先验的依据

当前关系模型起始参数见[关系模型](additive-relationship-v3.md#谱系与空间)。
本页区分固定相关结构、范围先验与后验范围，不另定义一套默认值。

## 研究假设中的固定尺度

Shcherbakova等（2023）*Societies of strangers do not speak less complex languages* 比较局部和区域两种固定Matérn相关结构：
前者超过约1000km时影响很小，后者允许数千公里相关。
作者代码固定local phi=1.25、regional phi=17、平滑参数kappa=1，另估效应尺度；
这不是给本项目SPDE名义范围设置相同先验。2024勘误修正距离计算，采用大圆距离，
不能把早期经纬度参数直接当km或移植为rho。
见[论文](https://doi.org/10.1126/sciadv.adf7704)、
[作者配置](https://github.com/OlenaShcherbakova/Sociodemographic_factors_complexity/blob/main/set_up_inla.R)、
[勘误](https://doi.org/10.1126/sciadv.adn6113)。
局部／区域是可比较的研究假设，不证明全部语言测量有相同相关距离。

## 分析地域与 PC 先验

Lindgren与Rue（2015）的SPDE演示把范围先验中位数设为近似分析域直径的五分之一，
使用当时参数化与对数尺度先验，作者称为经验选择；不是现代PC先验，不能据此直接论证全球模型3000km。
见[Lindgren 与 Rue，2015](https://doi.org/10.18637/jss.v063.i19)，[原文第12页](https://www.pure.ed.ac.uk/ws/portalfiles/portal/31304381/Bayesian_Spatial_Modelling_with_R_INLA.pdf)。

Fuglstad等（2019）的Matérn PC先验与INLA接口允许 P(rho<rho0)=p，让较短尺度的下尾概率可表达，
范围仍由资料更新。先验倾向较长范围和较小空间变异；论文模拟的p=0.05是敏感性研究，不是所有应用的通用距离。
见[方法论文2.2／3节](https://arxiv.org/html/1503.00256)与
[INLA参数说明](https://www.r-inla.org/learnmore/docs/reference/inla.spde2.pcmatern.html)。
p=0.05时rho0是下尾分位点，p=0.5时是中位数，同距离配不同p产生不同先验。

## 当前起始配置的解释

二维PC范围先验 F(r)=exp(−lambda/r)，lambda=−rho0·log(p)。
1000km中位配置对应 P(rho<500km)=25%、P(rho>3000km)=20.6%。
这由先验公式推导，不是拟合结果，也不代表各尺度有等量概率。
当前保存的实际规格可以显式另选有依据配置，不回写旧结果。

本项目报告球面SPDE名义范围；积分约束后的实际相关不等于平面Matérn距离公式，
更不能将范围解释为已测定的接触传播距离。距离分布只提供采样尺度背景，不能估计相关范围。
1000km／mesh_globe=32是起始配置，具体测量、局部地域与完整先验敏感性仍需研究判断。
