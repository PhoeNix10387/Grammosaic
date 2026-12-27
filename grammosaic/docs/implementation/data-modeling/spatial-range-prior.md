# 空间范围先验的依据

[空间组件](../../../../research-methods/src/research_methods/dependence/components.R)在球面上构造场，接收公里为单位的范围参数、尾概率、场的尺度参数、坐标与网格设置。
需要区分固定相关结构、范围先验与拟合后得到的范围分布。

## 研究假设中的固定尺度

Shcherbakova等（2023）*Societies of strangers do not speak less complex languages* 比较局部和区域两种固定Matérn相关结构：
前者超过约1000km时影响很小，后者允许数千公里相关。
作者代码固定local phi=1.25、regional phi=17、平滑参数kappa=1，另估效应尺度；
这不是给本项目SPDE名义范围设置相同先验。2024勘误修正距离计算，采用大圆距离，
不能把早期经纬度参数直接当km或移植为rho。
见[论文](https://doi.org/10.1126/sciadv.adf7704)、
[作者配置](https://github.com/OlenaShcherbakova/Sociodemographic_factors_complexity/blob/3abede874ed1ad57751ca01f7e0094a7df159675/set_up_inla.R#L4-L6)、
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

## 如何解释一组参数

二维 PC 范围先验的累积分布为 $F(r)=\exp(-\lambda/r)$，其中 $\lambda=-\rho_0\log p$。若把 1,000 km 设为中位数，先验下范围小于 500 km 的概率为 25%，超过 3,000 km 的概率约为 20.6%。这是由先验推得的数值。在研究中采用这组参数还需要给出与观察范围相符的理由。

球面 SPDE 的名义范围描述模型中的相关尺度。积分约束后的实际相关不必等于平面 Matérn 距离公式。观察点的距离分布可说明资料在多大空间尺度上提供对照，不能据此将名义范围解释为语言接触的传播距离。使用社会位置时，要报告社会与语言的对应及权重。更换位置或网格时应同时核对有效样本及模型结果。
