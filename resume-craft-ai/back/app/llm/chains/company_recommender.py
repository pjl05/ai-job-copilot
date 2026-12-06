"""Company-job recommender chain.

For a given user (resume + job recommendation), ask DeepSeek to
rank the static company library (13 categories, ~250 companies) and
return the Top 18 worth applying to.

The chain deliberately keeps a **text dump of the company library**
as part of the prompt rather than asking the LLM to call a function —
it's small enough (well under 20k tokens) and removes the need for
tool plumbing. The model is told to ONLY return companies that
appear in the library by name.
"""
from __future__ import annotations

import json
import re
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel

from app.core.config import settings
from app.core.logging import get_logger
from app.llm.providers import get_llm, is_llm_configured

log = get_logger("company_recommender")


# 13 大类、共 250 家大厂（与前端 CompanyJobsPage 保持一致）。
# schema: (key, title, icon, [(name, url, default_positions), ...])
COMPANY_LIBRARY: list[tuple[str, str, str, list[tuple[str, str, list[str]]]]] = [
    (
        "internet", "互联网大厂", "🌐",
        [
            ("腾讯社招", "https://careers.tencent.com", ["产品", "前端", "后端", "算法"]),
            ("腾讯校招", "https://join.qq.com", ["产品", "前端", "后端", "算法"]),
            ("阿里巴巴", "https://talent.alibaba.com", ["产品", "前端", "后端", "算法"]),
            ("阿里云招聘", "https://careers.aliyun.com", ["云", "解决方案架构师", "销售"]),
            ("蚂蚁集团", "https://talent.antgroup.com", ["算法", "风控", "产品"]),
            ("字节跳动", "https://jobs.bytedance.com", ["产品", "算法", "前端", "后端", "运营"]),
            ("百度", "https://talent.baidu.com", ["算法", "产品", "前端", "后端"]),
            ("京东社招", "https://zhaopin.jd.com", ["运营", "供应链", "产品"]),
            ("京东校招", "https://campus.jd.com", ["运营", "供应链", "产品"]),
            ("美团", "https://zhaopin.meituan.com", ["产品", "算法", "运营"]),
            ("滴滴出行", "https://talent.didiglobal.com", ["算法", "产品", "运营"]),
            ("小米集团", "https://hr.xiaomi.com", ["硬件", "嵌入式", "产品"]),
            ("快手", "https://zhaopin.kuaishou.cn", ["产品", "算法", "运营"]),
            ("网易", "https://campus.163.com", ["产品", "内容", "运营"]),
            ("拼多多", "https://careers.pddglobalhr.com", ["产品", "算法", "运营"]),
            ("小红书", "https://job.xiaohongshu.com", ["内容运营", "产品", "算法"]),
            ("携程", "https://job.ctrip.com", ["产品", "运营", "算法"]),
            ("贝壳找房", "https://campus.ke.com", ["产品", "运营"]),
            ("知乎", "https://careers.zhihu.com", ["内容", "产品", "运营"]),
            ("B 站哔哩哔哩", "https://hr.bilibili.com", ["内容", "产品", "运营"]),
            ("搜狐", "https://hr.sohu.com", ["内容", "产品", "运营"]),
            ("新浪", "https://hr.sina.com.cn", ["内容", "产品", "运营"]),
            ("奇安信 360", "https://hr.360.cn", ["安全", "算法", "后端"]),
            ("去哪儿网", "https://job.qunar.com", ["产品", "运营"]),
            ("猿辅导", "https://hr.yuanfudao.com", ["产品", "运营", "内容"]),
            ("米哈游（原神）", "https://campus.mihoyo.com", ["游戏策划", "技术美术", "客户端"]),
            ("叠纸游戏", "https://career.papegames.com/campus/position/list", ["游戏策划", "技术美术", "运营"]),
            ("莉莉丝游戏", "https://jobs.lilith.com", ["游戏策划", "技术美术", "运营"]),
            ("完美世界", "https://recruit.games.wanmei.com/", ["游戏策划", "客户端", "运营"]),
            ("畅游", "https://campus.changyou.com", ["游戏策划", "客户端"]),
            ("心动公司", "https://www.xd.com/hr/", ["游戏策划", "运营"]),
            ("鹰角网络", "https://campus.hypergryph.com", ["游戏策划", "技术美术", "运营"]),
            ("网易游戏", "https://game.campus.163.com", ["游戏策划", "客户端", "运营"]),
            ("阿里达摩院", "https://damo.alibaba.com/careers", ["算法研究员", "AI 工程师"]),
            ("阿里云智能", "https://careers.aliyun.com", ["云架构师", "解决方案"]),
            ("腾讯云", "https://join.tencent-cloud.com", ["云架构师", "解决方案"]),
            ("火山引擎（字节云）", "https://jobs.bytedance.com/campus", ["云架构师", "解决方案"]),
            ("百度智能云", "https://talent.baidu.com", ["云架构师", "解决方案"]),
            ("金山云", "https://campus.ksyun.com", ["云架构师", "解决方案"]),
            ("用友网络", "http://career.yonyou.com", ["ERP 实施", "产品", "客户成功"]),
            ("金蝶软件", "https://campus.51job.com/kingdee/", ["ERP 实施", "产品", "客户成功"]),
            ("深信服科技", "https://hr.sangfor.com", ["安全", "网络", "后端"]),
            ("启明星辰", "https://venustech2.zhiye.com/campus/jobs", ["安全", "网络"]),
            ("天融信", "https://topsec.zhiye.com/", ["安全", "网络"]),
            ("商汤科技", "https://www.sensetime.com/careers", ["算法", "AI 工程师"]),
            ("旷视科技", "https://www.megvii.com/careers", ["算法", "AI 工程师"]),
            ("云从科技", "http://campus.cloudwalk.cn/", ["算法", "AI 工程师"]),
            ("依图科技", "https://www.yitutech.com/join", ["算法", "AI 工程师"]),
            ("智谱 AI", "https://www.zhipuai.cn/career", ["大模型算法", "NLP"]),
            ("百川智能", "https://campus.baichuan-inc.com/", ["大模型算法", "NLP"]),
            ("字节跳动朝夕光年（游戏）", "https://jobs.bytedance.com/campus", ["游戏策划", "技术美术", "运营"]),
            ("贝壳租房链家总部", "https://campus.ke.com", ["产品", "运营"]),
            ("同程旅行", "http://join.ly.com", ["产品", "运营"]),
            ("飞猪旅行", "https://campus.alibaba.com", ["产品", "运营"]),
            ("哈啰出行", "https://careers.hellobike.com", ["产品", "运营", "算法"]),
            ("闪送", "https://www.ishansong.com/recruit", ["运营", "市场"]),
            ("极兔速递", "https://www.jtexpress.com.cn/recruit", ["运营", "供应链"]),
            ("小红书商业化", "https://job.xiaohongshu.com", ["商业化产品", "广告投放", "运营"]),
            ("斗鱼直播", "https://campus.douyu.com", ["内容", "运营"]),
            ("B 站游戏分部", "https://campus.bilibili.com", ["游戏策划", "运营"]),
            ("脉脉", "https://maimai.zhiye.com", ["产品", "运营"]),
            ("虎嗅", "mailto:jobs@huxiu.com", ["内容", "记者"]),
            ("36氪", "https://zhaopin.36kr.com", ["内容", "记者", "运营"]),
            ("荔枝", "https://jobs.lizhiinc.com", ["产品", "内容"]),
            ("喜马拉雅", "https://jobs.ximalaya.com", ["内容", "运营", "产品"]),
            ("爱奇艺", "https://campus.iqiyi.com", ["内容", "运营", "产品"]),
            ("优酷", "https://campus.alibaba.com", ["内容", "运营", "产品"]),
            ("芒果TV", "https://app.mokahr.com/campus-recruitment/mgtv/44490", ["内容", "运营", "产品"]),
            ("搜狐视频", "https://app.mokahr.com/su/ozxnwp", ["内容", "运营", "产品"]),
            ("作业帮", "https://app.mokahr.com/campus-recruitment/zuoyebang/150514", ["产品", "运营", "教学"]),
            ("好未来", "https://app.mokahr.com/campus-recruitment/tal/95443", ["产品", "运营", "教学"]),
            ("58同城 & 安居客", "https://campus.58.com", ["产品", "运营", "销售"]),
            ("赶集直招", "https://campus.58.com", ["产品", "运营", "销售"]),
            ("去哪儿旅行", "https://campus.qunar.com", ["产品", "运营"]),
            ("美图公司", "https://campus.meitu.com", ["产品", "算法", "客户端"]),
        ],
    ),
    (
        "hardware", "通信 / 电子硬件", "📡",
        [
            ("华为", "https://career.huawei.com", ["嵌入式", "硬件", "算法", "IC"]),
            ("中兴通讯", "https://job.zte.com.cn", ["嵌入式", "通信", "硬件"]),
            ("OPPO", "https://careers.oppo.com", ["嵌入式", "硬件", "产品"]),
            ("vivo", "https://hr.vivo.com", ["嵌入式", "硬件", "产品"]),
            ("一加 OnePlus", "https://www.oneplus.com", ["嵌入式", "硬件", "产品"]),
            ("联想中国", "https://talent.lenovo.com.cn", ["嵌入式", "硬件"]),
            ("海信集团", "https://hisense.hotjob.cn", ["嵌入式", "硬件"]),
            ("TCL 科技", "https://tcl.jobs.feishu.cn", ["嵌入式", "硬件"]),
            ("京东方 BOE", "https://www.boe.com", ["材料", "工艺", "硬件"]),
            ("中芯国际", "https://www.smics.com", ["工艺", "IC"]),
            ("寒武纪", "https://www.cambricon.com", ["AI 芯片", "算法"]),
            ("地平线", "https://horizon.ai", ["自动驾驶算法", "AI 芯片"]),
            ("海光信息", "https://www.hygon.cn/career", ["IC", "后端"]),
            ("兆易创新", "https://www.giga-device.com", ["IC", "嵌入式"]),
            ("汇顶科技", "https://www.goodix.com", ["IC", "嵌入式"]),
            ("长电科技", "https://www.jcetglobal.com", ["封装", "工艺"]),
            ("紫光集团", "https://www.unigroup.com.cn", ["IC", "嵌入式"]),
            ("锐捷网络", "https://ruijie.hotjob.cn", ["网络", "后端"]),
            ("深信服", "https://hr.sangfor.com", ["网络", "安全", "后端"]),
            ("科大讯飞", "https://campus.iflytek.com", ["算法", "NLP", "语音"]),
        ],
    ),
    (
        "telecom", "三大运营商", "📶",
        [
            ("中国移动", "https://job.10086.cn", ["通信", "网络", "IT 系统"]),
            ("中国电信", "https://job.chinatelecom.com.cn", ["通信", "网络", "IT 系统"]),
            ("中国联通", "https://zhaopin.chinaunicom.com", ["通信", "网络", "IT 系统"]),
            ("中国移动设计院", "https://job.10086.cn", ["通信", "网络规划"]),
            ("中国通服", "https://job.chinatelecom.com.cn", ["通信", "IT 系统"]),
            ("铁塔集团", "https://www.china-tower.com", ["通信", "运维"]),
        ],
    ),
    (
        "energy", "能源电力央企", "⚡",
        [
            ("国家电网", "https://zhaopin.sgcc.com.cn", ["电气", "电力系统", "继电保护"]),
            ("南方电网", "https://zhaopin.csg.cn", ["电气", "电力系统"]),
            ("中国石油", "https://zhaopin.cnpc.com.cn", ["化工", "工艺", "储运"]),
            ("中国石化", "https://job.sinopec.com", ["化工", "工艺", "储运"]),
            ("中国海油", "http://cnooc.zhaopin.com", ["工艺", "储运"]),
            ("国家能源集团", "https://zhaopin.chnenergy.com.cn", ["电气", "化工", "工艺"]),
            ("中国华能", "https://www.chng.com.cn", ["电气", "热能"]),
            ("中国大唐", "https://www.china-cdt.com", ["电气", "热能"]),
            ("中国华电", "https://www.chd.com.cn", ["电气", "热能"]),
            ("国家电投", "https://www.spic.com.cn", ["电气", "新能源"]),
            ("三峡集团", "https://www.ctg.com.cn", ["电气", "水利"]),
            ("中广核", "https://www.cgn.com.cn", ["核工程", "电气"]),
            ("中国核电", "https://www.cnnp.com.cn", ["核工程", "电气"]),
            ("中国核工业集团", "https://cnnc.zhiye.com", ["核工程", "化工"]),
            ("中国电建", "https://www.powerchina.cn", ["电气", "工程管理"]),
            ("中国能建", "https://www.ceec.net.cn", ["电气", "工程管理"]),
            ("陕煤集团", "https://www.shccig.com", ["化工", "工艺"]),
            ("兖矿能源", "https://www.yanzhoucoal.com.cn", ["工艺", "采矿"]),
            ("潞安化工", "https://www.chinaluan.com", ["化工", "工艺"]),
            ("晋能控股", "https://www.jnkgjt.com.cn", ["采矿", "电气"]),
            ("国投集团", "https://www.sdic.com.cn", ["电气", "化工"]),
            ("华润电力", "https://www.crpower.com.cn", ["电气", "热能"]),
        ],
    ),
    (
        "construction", "建筑工程央企", "🏗️",
        [
            ("中国建筑", "https://cscec.zhiye.com", ["结构", "施工", "造价"]),
            ("中国中铁", "https://recruit.crec.cn", ["结构", "施工"]),
            ("中国铁建", "https://hr.crcc.cn", ["结构", "施工"]),
            ("中国交建", "https://www.ccccltd.cn", ["路桥", "施工"]),
            ("中国中冶", "https://www.mccgroup.com.cn", ["结构", "施工"]),
            ("中国五矿", "https://www.minmetals.com.cn", ["造价", "工程管理"]),
            ("中国有色集团", "https://www.cnmc.com.cn", ["采矿", "工艺"]),
            ("中国建材", "https://www.cnbm.com.cn", ["材料", "工艺"]),
            ("保利发展", "https://www.polycn.com", ["工程管理", "造价"]),
            ("绿地集团", "https://www.ldgroup.com", ["工程管理", "造价"]),
            ("中建科工", "https://cscec.zhiye.com", ["结构", "施工"]),
            ("中交一公局", "https://www.ccg1.com", ["路桥", "施工"]),
        ],
    ),
    (
        "aerospace", "航天航空军工央企", "🚀",
        [
            ("航天科技", "https://www.spacechina.com", ["嵌入式", "结构", "算法"]),
            ("航天科工", "https://www.casic.com.cn", ["嵌入式", "算法"]),
            ("航空工业", "https://www.avic.com", ["结构", "嵌入式"]),
            ("航发集团", "https://www.aecc.cn", ["动力", "材料"]),
            ("兵器工业", "https://www.norincogroup.com.cn", ["结构", "工艺"]),
            ("兵器装备", "https://www.csgc.com.cn", ["结构", "工艺"]),
            ("中国船舶", "https://www.cssc.net.cn", ["结构", "动力"]),
            ("中国电子 CEC", "https://www.cec.com.cn", ["嵌入式", "IC"]),
            ("中国电科 CETC", "https://www.cetc.com.cn", ["嵌入式", "雷达算法"]),
            ("中国中车", "https://www.crrcgc.cc", ["机械", "嵌入式"]),
            ("航天三江", "https://www.casic.com.cn", ["嵌入式", "算法"]),
            ("航天八院", "https://sast.zhiye.com", ["嵌入式", "结构"]),
            ("航空工业西飞", "https://www.xac.com.cn", ["结构", "工艺"]),
            ("航空工业成飞", "https://www.cac.com.cn", ["结构", "工艺"]),
            ("中国火箭", "https://www.cascspace.com", ["结构", "工艺"]),
        ],
    ),
    (
        "bank", "国有六大行 + 股份制银行", "🏦",
        [
            ("工行", "https://job.icbc.com.cn", ["客户经理", "风控", "信息科技"]),
            ("农行", "https://career.abchina.com.cn", ["客户经理", "风控", "信息科技"]),
            ("中行", "https://www.boc.cn/aboutboc/bi4/", ["客户经理", "风控", "信息科技"]),
            ("建行", "http://job.ccb.com", ["客户经理", "风控", "信息科技"]),
            ("交行", "https://job.bankcomm.com", ["客户经理", "风控", "信息科技"]),
            ("邮储银行", "https://www.psbc.com/cn/gyyc/rczp/xyzp/", ["客户经理", "风控"]),
            ("招行", "https://career.cmbchina.com", ["客户经理", "产品", "风控"]),
            ("浦发", "https://job.spdb.com.cn", ["客户经理", "风控", "信息科技"]),
            ("中信银行", "https://www.citicbank.com", ["客户经理", "风控"]),
            ("光大", "https://www.cebbank.com/site/hr/index.html", ["客户经理", "风控"]),
            ("民生", "https://career.cmbc.com.cn", ["客户经理", "风控"]),
            ("兴业", "https://www.cib.com.cn", ["客户经理", "风控"]),
            ("华夏", "https://www.hxb.com.cn", ["客户经理", "风控"]),
            ("平安银行", "https://talent.pingan.com", ["产品", "风控", "信息科技"]),
            ("浙商", "https://www.czbank.com", ["客户经理", "风控"]),
            ("恒丰", "https://www.hfbank.com.cn", ["客户经理", "风控"]),
            ("渤海", "https://www.cbhb.com.cn", ["客户经理", "风控"]),
            ("广发", "https://www.cgbchina.com.cn", ["客户经理", "风控"]),
            ("北京银行", "https://www.bankofbeijing.com.cn", ["客户经理", "信息科技"]),
            ("上海银行", "https://www.bosc.cn", ["客户经理", "信息科技"]),
        ],
    ),
    (
        "insurance", "保险金融头部", "🛡️",
        [
            ("中国人寿", "http://www.chinalife.com.cn", ["精算", "核保", "理赔"]),
            ("中国人保", "https://www.picc.com", ["精算", "核保", "理赔"]),
            ("中国平安", "https://talent.pingan.com", ["精算", "产品", "AI"]),
            ("太平洋保险", "https://www.cpic.com", ["精算", "核保", "理赔"]),
            ("新华保险", "https://www.newchinalife.com", ["精算", "核保", "理赔"]),
            ("阳光保险", "https://www.ygbx.com", ["精算", "核保"]),
            ("中信证券", "https://www.cs.ecitic.com", ["投研", "行业研究"]),
            ("国泰君安", "https://www.gtja.com", ["投研", "行业研究"]),
            ("东方证券", "https://www.orientsec.com.cn", ["投研", "行业研究"]),
            ("华泰证券", "https://www.htsc.com.cn", ["投研", "行业研究"]),
        ],
    ),
    (
        "auto", "汽车整车 & 新能源", "🚗",
        [
            ("比亚迪", "https://job.byd.com", ["电池", "嵌入式", "自动驾驶"]),
            ("吉利", "https://campus.geely.com", ["自动驾驶", "嵌入式", "电池"]),
            ("长城汽车", "https://gwm.zhiye.com", ["自动驾驶", "嵌入式", "电池"]),
            ("广汽集团", "https://www.gagc.com.cn", ["自动驾驶", "嵌入式"]),
            ("上汽集团", "https://www.saicgroup.com", ["自动驾驶", "嵌入式"]),
            ("一汽集团", "https://zhaopin.faw.com.cn", ["自动驾驶", "嵌入式"]),
            ("东风集团", "https://zhaopin.dongfeng.net", ["自动驾驶", "嵌入式"]),
            ("蔚来", "https://nio.jobs.feishu.cn", ["自动驾驶", "嵌入式", "电池"]),
            ("小鹏", "https://xiaopeng.jobs.feishu.cn", ["自动驾驶", "嵌入式"]),
            ("理想", "https://lixiang.com/joinus", ["自动驾驶", "嵌入式"]),
            ("极氪", "https://www.zeekr.com", ["自动驾驶", "嵌入式"]),
            ("哪吒", "https://www.nezhaauto.com", ["自动驾驶", "嵌入式"]),
            ("零跑", "https://www.leapmotor.com", ["自动驾驶", "嵌入式"]),
            ("赛力斯", "https://www.seres.com.cn", ["自动驾驶", "嵌入式"]),
            ("奇瑞", "https://www.chery.cn", ["自动驾驶", "嵌入式"]),
            ("北汽", "https://www.baicgroup.com.cn", ["自动驾驶", "嵌入式"]),
            ("长安汽车", "http://changan.zhiye.com", ["自动驾驶", "嵌入式"]),
            ("宁德时代", "https://talent.catl.com", ["电池", "材料", "电芯"]),
        ],
    ),
    (
        "logistics", "物流零售快消", "📦",
        [
            ("顺丰", "https://campus.sf-express.com", ["供应链", "运营"]),
            ("中通", "https://hr.zto.com", ["供应链", "运营"]),
            ("圆通", "https://www.yto.net.cn", ["供应链", "运营"]),
            ("韵达", "https://www.yundaex.com", ["供应链", "运营"]),
            ("中国邮政", "https://www.chinapost.com.cn", ["供应链", "运营"]),
            ("永辉", "https://www.yonghui.com.cn", ["采购", "运营"]),
            ("苏宁易购", "https://campus.suning.cn/rps-campus/", ["电商运营", "采购"]),
            ("华润万家", "https://www.crv.com.cn", ["采购", "运营"]),
            ("农夫山泉", "https://www.nongfushanquan.com", ["品牌", "营销"]),
            ("伊利", "https://www.yili.com", ["品牌", "营销", "供应链"]),
            ("蒙牛", "https://www.mengniu.com.cn", ["品牌", "营销", "供应链"]),
            ("娃哈哈", "https://www.wahaha.com.cn", ["品牌", "营销", "供应链"]),
            ("统一", "https://www.uni-president.com.cn", ["品牌", "营销", "供应链"]),
            ("海天味业", "https://www.haitian-food.com/recruit", ["品牌", "供应链"]),
            ("洽洽食品", "https://www.qiaqiafood.com", ["品牌", "供应链"]),
            ("百联集团", "https://www.blgroup.com.cn", ["运营", "采购"]),
            ("物美", "https://www.wumart.com", ["运营", "采购"]),
        ],
    ),
    (
        "travel", "文旅航空交通", "✈️",
        [
            ("国航", "http://zhaopin.airchina.com.cn", ["地面服务", "运营", "乘务"]),
            ("东航", "https://job.ceair.com", ["地面服务", "运营", "乘务"]),
            ("南航", "https://job.csair.com", ["地面服务", "运营", "乘务"]),
            ("海航", "https://recruitment.hnair.com", ["地面服务", "运营", "乘务"]),
            ("春秋航空", "https://www.springairlines.com", ["地面服务", "运营", "乘务"]),
            ("中国铁路招聘", "https://rczp.china-railway.com.cn", ["运营", "工程"]),
            ("中旅集团", "https://www.ctg.cn", ["运营", "营销"]),
            ("华侨城", "https://www.octgroup.com", ["运营", "营销"]),
            ("万达", "https://www.wanda.cn", ["运营", "营销"]),
            ("宋城演艺", "https://www.songcn.com/career", ["演艺", "运营"]),
            ("上海机场", "https://www.shairport.com", ["地面服务", "运营"]),
            ("首都机场", "https://www.bcia.com.cn", ["地面服务", "运营"]),
        ],
    ),
    (
        "pharma", "医药生物", "💊",
        [
            ("恒瑞医药", "https://www.hengrui.com", ["临床", "研发", "注册"]),
            ("迈瑞医疗", "https://www.mindray.com", ["研发", "临床", "器械"]),
            ("药明康德", "https://www.wuxiapptec.com/careers", ["研发", "合成", "CRO"]),
            ("百济神州", "https://www.beigene.cn", ["临床", "研发", "注册"]),
            ("信达生物", "https://www.innoventbio.com/career", ["研发", "临床", "注册"]),
            ("复星医药", "https://www.fosunpharma.com/careers", ["研发", "临床", "注册"]),
            ("云南白药", "https://www.yunnanbaiyao.com.cn", ["研发", "市场医学"]),
            ("同仁堂", "https://www.tongrentang.com", ["研发", "市场医学"]),
            ("国药集团", "https://www.sinopharm.com", ["研发", "市场医学"]),
            ("上药集团", "https://www.sinepharm.com/recruit", ["研发", "市场医学"]),
            ("齐鲁制药", "https://www.qilu-pharma.com", ["研发", "工艺"]),
            ("爱尔眼科", "https://www.aierchina.com", ["临床", "市场医学"]),
            ("泰格医药", "https://www.tigermed.com/career", ["临床", "注册", "CRO"]),
        ],
    ),
    (
        "tobacco", "烟草 & 官方招聘聚合", "🏛️",
        [
            ("中国烟草总公司招聘", "https://www.tobacco.gov.cn", ["综合管理", "信息技术"]),
            ("国聘网", "https://www.iguopin.com", ["平台投递"]),
            ("国家大学生就业服务平台", "https://www.ncss.cn", ["平台投递"]),
            ("中国公共招聘网", "http://job.mohrss.gov.cn", ["平台投递"]),
            ("中智招聘", "https://www.ciicscjob.com", ["平台投递"]),
            ("国资委央企招聘专栏", "http://www.sasac.gov.cn", ["平台投递"]),
            ("中国人才网", "https://www.newjobs.com.cn", ["平台投递"]),
            ("前程无忧国企专区", "https://www.51job.com", ["平台投递"]),
            ("智联招聘央企通道", "https://www.zhaopin.com", ["平台投递"]),
            ("北森招聘入口", "https://www.beisen.com/career", ["平台投递"]),
        ],
    ),
]


def library_total() -> int:
    return sum(len(items) for _, _, _, items in COMPANY_LIBRARY)


def library_for_prompt() -> str:
    """Compact one-line-per-company text. ~250 lines, well under 20k tokens."""
    lines: list[str] = []
    for key, title, icon, items in COMPANY_LIBRARY:
        lines.append(f"## {icon} {title}（{len(items)} 家）")
        for name, url, positions in items:
            pos_str = " / ".join(positions) if positions else "综合"
            lines.append(f"- {name} | 官网={url} | 常见岗位: {pos_str}")
    return "\n".join(lines)


async def recommend_companies(
    *,
    profile: dict,
    llm: BaseChatModel | None = None,
) -> dict:
    """Ask DeepSeek to rank the company library for the user.

    Returns a dict with the same shape as the front-end expects:
    {
      "fingerprint": str,
      "generated_at": str,
      "profile_summary": { ... },
      "algorithm_steps": [str, ...],
      "companies": [ {name, url, category_key, category_title, category_icon, score, reason, positions}, ... ],
      "scanned_count": int,
    }
    """
    fingerprint = profile.get("fingerprint", "")
    if not is_llm_configured():
        return _fallback(profile, fingerprint, reason="LLM_API_KEY 未配置")

    if llm is None:
        llm = get_llm().bind(temperature=0.3, max_tokens=4096)

    prompt = _build_prompt(profile)

    log.info(
        "company_recommender_calling_llm",
        extra={"resume_id": profile.get("resume_id", "")},
    )
    try:
        response = await llm.ainvoke(prompt)
    except Exception as e:  # noqa: BLE001
        log.exception("company_recommender_llm_call_failed", error=str(e))
        return _fallback(profile, fingerprint, reason=f"LLM 调用失败：{e}")

    content = response.content if hasattr(response, "content") else str(response)
    parsed = _extract_json(content)
    if not parsed:
        log.warning("company_recommender_json_parse_failed", content=str(content)[:500])
        return _fallback(profile, fingerprint, reason="LLM 返回无法解析")

    # Build category lookup for filling in icon/title/key from the name.
    by_name: dict[str, tuple[str, str, str, list[str]]] = {}
    for key, title, icon, items in COMPANY_LIBRARY:
        for name, url, positions in items:
            by_name[name] = (key, title, icon, positions)

    companies_raw = parsed.get("companies", []) or []
    companies: list[dict] = []
    for item in companies_raw[:18]:
        try:
            name = str(item.get("name", "")).strip()
            if not name or name not in by_name:
                continue
            key, title, icon, default_positions = by_name[name]
            url = str(item.get("url") or by_name[name][0][1] if False else item.get("url") or _url_of(name))
            # Fallback to library URL if LLM didn't echo it back.
            if not url:
                url = _url_of(name)
            score = int(item.get("score", 60))
            score = max(0, min(100, score))
            reason = str(item.get("reason", "")).strip() or "基于你的画像匹配。"
            positions = item.get("positions") or default_positions[:3]
            if not isinstance(positions, list):
                positions = [str(positions)]
            companies.append({
                "name": name,
                "url": url,
                "category_key": key,
                "category_title": title,
                "category_icon": icon,
                "score": score,
                "reason": reason,
                "positions": [str(p) for p in positions][:3],
            })
        except Exception as e:  # noqa: BLE001
            log.warning("company_recommender_item_skipped", error=str(e))
            continue

    if not companies:
        return _fallback(profile, fingerprint, reason="LLM 返回为空")

    return {
        "fingerprint": fingerprint,
        "generated_at": _now_iso(),
        "profile_summary": {
            "education": profile.get("education", ""),
            "major": profile.get("major", ""),
            "degree": profile.get("degree", ""),
            "top_skills": profile.get("top_skills", []),
            "project_hints": profile.get("project_hints", []),
            "recommended_roles": profile.get("recommended_roles", []),
        },
        "algorithm_steps": [
            "读取用户的简历画像（专业 / 技能 / 项目关键词）以及已有的岗位推荐方向，构建「用户画像向量」。",
            "将画像与 13 大类共 250+ 家公司逐一比对，DeepSeek 给出 0~100 的语义匹配分。",
            "按行业分组保留得分最高的公司，跨行业取 Top 18。",
            "为每家公司生成 1~2 句「为什么推荐」以及「可投递的具体岗位」（结合岗位推荐方向 + 该公司招聘重点）。",
        ],
        "companies": companies,
        "scanned_count": library_total(),
    }


def _url_of(name: str) -> str:
    for _, _, _, items in COMPANY_LIBRARY:
        for n, url, _ in items:
            if n == name:
                return url
    return ""


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _extract_json(content: str) -> dict | None:
    """Pull the first JSON object out of a model response.

    Handles:
      - ```json ... ``` fenced blocks
      - ``` ... ``` (no language tag)
      - bare JSON in the first/last line
    """
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", content, re.DOTALL)
    if fence:
        try:
            return json.loads(fence.group(1))
        except json.JSONDecodeError:
            pass
    # Fallback: find the outermost { ... } pair.
    start = content.find("{")
    end = content.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(content[start : end + 1])
        except json.JSONDecodeError:
            return None
    return None


def _fallback(profile: dict, fingerprint: str, *, reason: str) -> dict:
    """Last-resort response: a small list of neutral recommendations.

    Triggered when the LLM is unavailable or its output is unusable.
    The user still gets something useful instead of a 500.
    """
    log.warning("company_recommender_using_fallback", reason=reason)
    # Pick one company per category to give a stable shape.
    picks: list[dict] = []
    for key, title, icon, items in COMPANY_LIBRARY:
        if not items:
            continue
        name, url, positions = items[0]
        picks.append({
            "name": name,
            "url": url,
            "category_key": key,
            "category_title": title,
            "category_icon": icon,
            "score": 50,
            "reason": "降级推荐：模型暂不可用，请稍后重试。",
            "positions": positions[:3] or ["综合"],
        })
        if len(picks) >= 12:
            break
    return {
        "fingerprint": fingerprint,
        "generated_at": _now_iso(),
        "profile_summary": {
            "education": profile.get("education", ""),
            "major": profile.get("major", ""),
            "degree": profile.get("degree", ""),
            "top_skills": profile.get("top_skills", []),
            "project_hints": profile.get("project_hints", []),
            "recommended_roles": profile.get("recommended_roles", []),
        },
        "algorithm_steps": [
            "⚠ 当前为降级输出（" + reason + "）。",
            "默认按行业分类各取 1 家代表公司，请结合自身偏好筛选。",
            "稍后重试可恢复 DeepSeek 智能推荐。",
        ],
        "companies": picks,
        "scanned_count": library_total(),
    }


def _build_prompt(profile: dict) -> str:
    library_text = library_for_prompt()
    return f"""你是一位资深的求职规划顾问。下面是用户的简历画像 + 已推荐的岗位方向，请从下方《大厂库》中挑出 18 家最适合投递的公司，并按 0~100 给出匹配分与推荐理由。

## 用户画像

- 学校：{profile.get("education", "—")}
- 专业：{profile.get("major", "—")}
- 学位：{profile.get("degree", "—")}
- 技能（最多 12 项）：{_join(profile.get("top_skills", []))}
- 项目关键词（最多 5 项）：{_join(profile.get("project_hints", []))}
- 已推荐岗位方向：{_join(profile.get("recommended_roles", []))}

## 大厂库（共 {library_total()} 家，按 13 大行业分类）

{library_text}

## 输出要求（严格遵守）

请输出 JSON，不要包含其他内容。JSON 结构：

```json
{{
  "companies": [
    {{
      "name": "必须是大厂库里已有的公司名，一字不差",
      "url": "该公司招聘官网（直接复制大厂库中的 url）",
      "score": 0~100 的整数，越高越匹配，
      "reason": "1~2 句中文，告诉用户为什么推荐这家公司，引用用户的具体技能/专业/已推荐岗位",
      "positions": ["可投递的具体岗位 1", "可投递的具体岗位 2", "可投递的具体岗位 3"]
    }}
  ]
}}
```

要求：
1. 只能从「大厂库」里挑公司，不要杜撰。
2. 跨行业分布合理（覆盖 5~10 个分类），不要全部堆在「互联网大厂」。
3. 用户是应届毕业生 / 在校生时优先考虑校招友好度高的公司。
4. 文科 / 管理类背景时优先考虑国央企、银行、运营商、烟草、官方平台。
5. 硬核工科（芯片、嵌入式、通信、自动化）时优先考虑硬件/能源/航天航空/汽车相关公司。
6. 同一分类下最多 3 家公司，避免重复。
7. score 必须是整数；可全部为 50~95 之间，不要全部相同。
8. 返回的 name / url 必须能在「大厂库」中找到原样。
9. 严格只返回 JSON，禁止任何解释性文字。"""


def _join(items: list[str], sep: str = "、") -> str:
    return sep.join([str(x) for x in items if x]) if items else "—"
