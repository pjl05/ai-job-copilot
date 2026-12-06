<script setup lang="ts">
/**
 * CompanyJobsPanel — v3 工作区右侧面板（设计文档 5.6）
 *
 * 由 v2 CompanyJobsPage 适配而来。适配原则（设计文档 5.6）：
 *   - 不重写业务逻辑，保留 13 大类 / ~250 家大厂数据、搜索过滤、computed、watchers、lifecycle
 *   - 移除 v2 TopBar、全屏 hero、4 格 stats 条、site-footer
 *   - 移除右侧浮动快定 rail（与工作区 RightEdgeSidebar 冲突；面板内冗余）
 *     —— observer / activeRailCat / railCollapsed 等状态与生命周期保留不动，
 *        仅移除 rail 模板元素，observer 后台空跑无副作用
 *   - hero 统计 / 公告入口收敛为 PanelShell header-actions 紧凑 chips
 *   - 秋招战报弹窗（Teleport to body）完整保留
 *   - bodyFill: false，公司列表自然滚动
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useAuthStore } from '../stores/auth'
import PanelShell from './PanelShell.vue'

interface Company {
  name: string
  url: string
}

interface Category {
  key: string
  title: string
  icon: string
  desc: string
  companies: Company[]
}

// 13 大类，约 250 家大厂（按用户清单 1:1 录入）
const categories: Category[] = [
  {
    key: 'internet',
    title: '互联网大厂',
    icon: '🌐',
    desc: '头部互联网 · 75 家',
    companies: [
      { name: '腾讯社招', url: 'https://careers.tencent.com' },
      { name: '腾讯校招', url: 'https://join.qq.com' },
      { name: '阿里巴巴', url: 'https://talent.alibaba.com' },
      { name: '阿里云招聘', url: 'https://careers.aliyun.com' },
      { name: '蚂蚁集团', url: 'https://talent.antgroup.com' },
      { name: '字节跳动', url: 'https://jobs.bytedance.com' },
      { name: '百度', url: 'https://talent.baidu.com' },
      { name: '京东社招', url: 'https://zhaopin.jd.com' },
      { name: '京东校招', url: 'https://campus.jd.com' },
      { name: '美团', url: 'https://zhaopin.meituan.com' },
      { name: '滴滴出行', url: 'https://talent.didiglobal.com' },
      { name: '小米集团', url: 'https://hr.xiaomi.com' },
      { name: '快手', url: 'https://zhaopin.kuaishou.cn' },
      { name: '网易', url: 'https://campus.163.com' },
      { name: '拼多多', url: 'https://careers.pddglobalhr.com' },
      { name: '小红书', url: 'https://job.xiaohongshu.com' },
      { name: '携程', url: 'https://job.ctrip.com' },
      { name: '贝壳找房', url: 'https://campus.ke.com' },
      { name: '知乎', url: 'https://careers.zhihu.com' },
      { name: 'B 站（哔哩哔哩）', url: 'https://hr.bilibili.com' },
      { name: '搜狐', url: 'https://hr.sohu.com' },
      { name: '新浪', url: 'https://hr.sina.com.cn' },
      { name: '奇安信（360）', url: 'https://hr.360.cn' },
      { name: '去哪儿网', url: 'https://job.qunar.com' },
      { name: '猿辅导', url: 'https://hr.yuanfudao.com' },
      { name: '米哈游（原神）', url: 'https://campus.mihoyo.com' },
      { name: '叠纸游戏', url: 'https://career.papegames.com/campus/position/list' },
      { name: '莉莉丝游戏', url: 'https://jobs.lilith.com' },
      { name: '完美世界', url: 'https://recruit.games.wanmei.com/' },
      { name: '畅游', url: 'https://campus.changyou.com' },
      { name: '心动公司', url: 'https://www.xd.com/hr/' },
      { name: '鹰角网络', url: 'https://campus.hypergryph.com' },
      { name: '网易游戏', url: 'https://game.campus.163.com' },
      { name: '阿里达摩院', url: 'https://damo.alibaba.com/careers' },
      { name: '阿里云智能', url: 'https://careers.aliyun.com' },
      { name: '腾讯云', url: 'https://join.tencent-cloud.com' },
      { name: '火山引擎（字节云）', url: 'https://jobs.bytedance.com/campus' },
      { name: '百度智能云', url: 'https://talent.baidu.com' },
      { name: '金山云', url: 'https://campus.ksyun.com' },
      { name: '用友网络', url: 'http://career.yonyou.com' },
      { name: '金蝶软件', url: 'https://campus.51job.com/kingdee/' },
      { name: '深信服科技', url: 'https://hr.sangfor.com' },
      { name: '启明星辰', url: 'https://venustech2.zhiye.com/campus/jobs' },
      { name: '天融信', url: 'https://topsec.zhiye.com/' },
      { name: '商汤科技', url: 'https://www.sensetime.com/careers' },
      { name: '旷视科技', url: 'https://www.megvii.com/careers' },
      { name: '云从科技', url: 'http://campus.cloudwalk.cn/' },
      { name: '依图科技', url: 'https://www.yitutech.com/join' },
      { name: '智谱 AI', url: 'https://www.zhipuai.cn/career' },
      { name: '百川智能', url: 'https://campus.baichuan-inc.com/' },
      { name: '字节跳动朝夕光年（游戏）', url: 'https://jobs.bytedance.com/campus' },
      { name: '贝壳租房链家总部', url: 'https://campus.ke.com' },
      { name: '同程旅行', url: 'http://join.ly.com' },
      { name: '飞猪旅行', url: 'https://campus.alibaba.com' },
      { name: '哈啰出行', url: 'https://careers.hellobike.com' },
      { name: '闪送', url: 'https://www.ishansong.com/recruit' },
      { name: '极兔速递', url: 'https://www.jtexpress.com.cn/recruit' },
      { name: '小红书商业化', url: 'https://job.xiaohongshu.com' },
      { name: '斗鱼直播', url: 'https://campus.douyu.com' },
      { name: 'B 站游戏分部', url: 'https://campus.bilibili.com' },
      { name: '脉脉', url: 'https://maimai.zhiye.com' },
      { name: '虎嗅', url: 'mailto:jobs@huxiu.com' },
      { name: '36氪', url: 'https://zhaopin.36kr.com' },
      { name: '荔枝', url: 'https://jobs.lizhiinc.com' },
      { name: '喜马拉雅', url: 'https://jobs.ximalaya.com' },
      { name: '爱奇艺', url: 'https://campus.iqiyi.com' },
      { name: '优酷', url: 'https://campus.alibaba.com' },
      { name: '芒果TV', url: 'https://app.mokahr.com/campus-recruitment/mgtv/44490' },
      { name: '搜狐视频', url: 'https://app.mokahr.com/su/ozxnwp' },
      { name: '作业帮', url: 'https://app.mokahr.com/campus-recruitment/zuoyebang/150514' },
      { name: '好未来', url: 'https://app.mokahr.com/campus-recruitment/tal/95443' },
      { name: '58同城 & 安居客', url: 'https://campus.58.com' },
      { name: '赶集直招', url: 'https://campus.58.com' },
      { name: '去哪儿旅行', url: 'https://campus.qunar.com' },
      { name: '美图公司', url: 'https://campus.meitu.com' },
    ],
  },
  {
    key: 'telecom',
    title: '通信 / 电子硬件',
    icon: '📡',
    desc: '通信与硬件大厂 · 20 家',
    companies: [
      { name: '华为', url: 'https://career.huawei.com' },
      { name: '中兴通讯', url: 'https://job.zte.com.cn' },
      { name: 'OPPO', url: 'https://careers.oppo.com' },
      { name: 'vivo', url: 'https://hr.vivo.com' },
      { name: '一加（OnePlus）', url: 'https://www.oneplus.com' },
      { name: '联想中国', url: 'https://talent.lenovo.com.cn' },
      { name: '海信集团', url: 'https://hisense.hotjob.cn' },
      { name: 'TCL 科技', url: 'https://tcl.jobs.feishu.cn' },
      { name: '京东方（BOE）', url: 'https://www.boe.com' },
      { name: '中芯国际', url: 'https://www.smics.com' },
      { name: '寒武纪', url: 'https://www.cambricon.com' },
      { name: '地平线', url: 'https://horizon.ai' },
      { name: '海光信息', url: 'https://www.hygon.cn/career' },
      { name: '兆易创新', url: 'https://www.giga-device.com' },
      { name: '汇顶科技', url: 'https://www.goodix.com' },
      { name: '长电科技', url: 'https://www.jcetglobal.com' },
      { name: '紫光集团', url: 'https://www.unigroup.com.cn' },
      { name: '锐捷网络', url: 'https://ruijie.hotjob.cn' },
      { name: '深信服', url: 'https://hr.sangfor.com' },
      { name: '科大讯飞', url: 'https://campus.iflytek.com' },
    ],
  },
  {
    key: 'carrier',
    title: '三大运营商',
    icon: '🛰️',
    desc: '通信运营商 · 6 家',
    companies: [
      { name: '中国移动', url: 'https://job.10086.cn' },
      { name: '中国电信', url: 'https://job.chinatelecom.com.cn' },
      { name: '中国联通', url: 'https://zhaopin.chinaunicom.com' },
      { name: '中国移动设计院', url: 'https://job.10086.cn' },
      { name: '中国通服', url: 'https://job.chinatelecom.com.cn' },
      { name: '铁塔集团', url: 'https://www.china-tower.com' },
    ],
  },
  {
    key: 'energy',
    title: '能源电力央企',
    icon: '⚡',
    desc: '能源 / 电力 / 化工 · 22 家',
    companies: [
      { name: '国家电网', url: 'https://zhaopin.sgcc.com.cn' },
      { name: '南方电网', url: 'https://zhaopin.csg.cn' },
      { name: '中国石油', url: 'https://zhaopin.cnpc.com.cn' },
      { name: '中国石化', url: 'https://job.sinopec.com' },
      { name: '中国海油', url: 'http://cnooc.zhaopin.com' },
      { name: '国家能源集团', url: 'https://zhaopin.chnenergy.com.cn' },
      { name: '中国华能', url: 'https://www.chng.com.cn' },
      { name: '中国大唐', url: 'https://www.china-cdt.com' },
      { name: '中国华电', url: 'https://www.chd.com.cn' },
      { name: '国家电投', url: 'https://www.spic.com.cn' },
      { name: '三峡集团', url: 'https://www.ctg.com.cn' },
      { name: '中广核', url: 'https://www.cgn.com.cn' },
      { name: '中国核电', url: 'https://www.cnnp.com.cn' },
      { name: '中国核工业集团', url: 'https://cnnc.zhiye.com' },
      { name: '中国电建', url: 'https://www.powerchina.cn' },
      { name: '中国能建', url: 'https://www.ceec.net.cn' },
      { name: '陕煤集团', url: 'https://www.shccig.com' },
      { name: '兖矿能源', url: 'https://www.yanzhoucoal.com.cn' },
      { name: '潞安化工', url: 'https://www.chinaluan.com' },
      { name: '晋能控股', url: 'https://www.jnkgjt.com.cn' },
      { name: '国投集团', url: 'https://www.sdic.com.cn' },
      { name: '华润电力', url: 'https://www.crpower.com.cn' },
    ],
  },
  {
    key: 'construction',
    title: '建筑工程央企',
    icon: '🏗️',
    desc: '建筑 / 基建 · 12 家',
    companies: [
      { name: '中国建筑', url: 'https://cscec.zhiye.com' },
      { name: '中国中铁', url: 'https://recruit.crec.cn' },
      { name: '中国铁建', url: 'https://hr.crcc.cn' },
      { name: '中国交建', url: 'https://www.ccccltd.cn' },
      { name: '中国中冶', url: 'https://www.mccgroup.com.cn' },
      { name: '中国五矿', url: 'https://www.minmetals.com.cn' },
      { name: '中国有色集团', url: 'https://www.cnmc.com.cn' },
      { name: '中国建材', url: 'https://www.cnbm.com.cn' },
      { name: '保利发展', url: 'https://www.polycn.com' },
      { name: '绿地集团', url: 'https://www.ldgroup.com' },
      { name: '中建科工', url: 'https://cscec.zhiye.com' },
      { name: '中交一公局', url: 'https://www.ccg1.com' },
    ],
  },
  {
    key: 'aerospace',
    title: '航天航空军工',
    icon: '🚀',
    desc: '航天 / 航空 / 船舶 · 15 家',
    companies: [
      { name: '航天科技', url: 'https://www.spacechina.com' },
      { name: '航天科工', url: 'https://www.casic.com.cn' },
      { name: '航空工业', url: 'https://www.avic.com' },
      { name: '航发集团', url: 'https://www.aecc.cn' },
      { name: '兵器工业', url: 'https://www.norincogroup.com.cn' },
      { name: '兵器装备', url: 'https://www.csgc.com.cn' },
      { name: '中国船舶', url: 'https://www.cssc.net.cn' },
      { name: '中国电子 CEC', url: 'https://www.cec.com.cn' },
      { name: '中国电科 CETC', url: 'https://www.cetc.com.cn' },
      { name: '中国中车', url: 'https://www.crrcgc.cc' },
      { name: '航天三江', url: 'https://www.casic.com.cn' },
      { name: '航天八院', url: 'https://sast.zhiye.com' },
      { name: '航空工业西飞', url: 'https://www.xac.com.cn' },
      { name: '航空工业成飞', url: 'https://www.cac.com.cn' },
      { name: '中国火箭', url: 'https://www.cascspace.com' },
    ],
  },
  {
    key: 'bank',
    title: '国有六大行 + 股份制银行',
    icon: '🏦',
    desc: '国有大行 + 股份行 · 20 家',
    companies: [
      { name: '工行', url: 'https://job.icbc.com.cn' },
      { name: '农行', url: 'https://career.abchina.com.cn' },
      { name: '中行', url: 'https://www.boc.cn/aboutboc/bi4/' },
      { name: '建行', url: 'http://job.ccb.com' },
      { name: '交行', url: 'https://job.bankcomm.com' },
      { name: '邮储银行', url: 'https://www.psbc.com/cn/gyyc/rczp/xyzp/' },
      { name: '招行', url: 'https://career.cmbchina.com' },
      { name: '浦发', url: 'https://job.spdb.com.cn' },
      { name: '中信银行', url: 'https://www.citicbank.com' },
      { name: '光大', url: 'https://www.cebbank.com/site/hr/index.html' },
      { name: '民生', url: 'https://career.cmbc.com.cn' },
      { name: '兴业', url: 'https://www.cib.com.cn' },
      { name: '华夏', url: 'https://www.hxb.com.cn' },
      { name: '平安银行', url: 'https://talent.pingan.com' },
      { name: '浙商', url: 'https://www.czbank.com' },
      { name: '恒丰', url: 'https://www.hfbank.com.cn' },
      { name: '渤海', url: 'https://www.cbhb.com.cn' },
      { name: '广发', url: 'https://www.cgbchina.com.cn' },
      { name: '北京银行', url: 'https://www.bankofbeijing.com.cn' },
      { name: '上海银行', url: 'https://www.bosc.cn' },
    ],
  },
  {
    key: 'insurance',
    title: '保险金融头部',
    icon: '🛡️',
    desc: '保险 + 头部券商 · 10 家',
    companies: [
      { name: '中国人寿', url: 'http://www.chinalife.com.cn' },
      { name: '中国人保', url: 'https://www.picc.com' },
      { name: '中国平安', url: 'https://talent.pingan.com' },
      { name: '太平洋保险', url: 'https://www.cpic.com' },
      { name: '新华保险', url: 'https://www.newchinalife.com' },
      { name: '阳光保险', url: 'https://www.ygbx.com' },
      { name: '中信证券', url: 'https://www.cs.ecitic.com' },
      { name: '国泰君安', url: 'https://www.gtja.com' },
      { name: '东方证券', url: 'https://www.orientsec.com.cn' },
      { name: '华泰证券', url: 'https://www.htsc.com.cn' },
    ],
  },
  {
    key: 'auto',
    title: '汽车整车 & 新能源',
    icon: '🚗',
    desc: '整车 + 造车新势力 · 18 家',
    companies: [
      { name: '比亚迪', url: 'https://job.byd.com' },
      { name: '吉利', url: 'https://campus.geely.com' },
      { name: '长城汽车', url: 'https://gwm.zhiye.com' },
      { name: '广汽集团', url: 'https://www.gagc.com.cn' },
      { name: '上汽集团', url: 'https://www.saicgroup.com' },
      { name: '一汽集团', url: 'https://zhaopin.faw.com.cn' },
      { name: '东风集团', url: 'https://zhaopin.dongfeng.net' },
      { name: '蔚来', url: 'https://nio.jobs.feishu.cn' },
      { name: '小鹏', url: 'https://xiaopeng.jobs.feishu.cn' },
      { name: '理想', url: 'https://lixiang.com/joinus' },
      { name: '极氪', url: 'https://www.zeekr.com' },
      { name: '哪吒', url: 'https://www.nezhaauto.com' },
      { name: '零跑', url: 'https://www.leapmotor.com' },
      { name: '赛力斯', url: 'https://www.seres.com.cn' },
      { name: '奇瑞', url: 'https://www.chery.cn' },
      { name: '北汽', url: 'https://www.baicgroup.com.cn' },
      { name: '长安汽车', url: 'http://changan.zhiye.com' },
      { name: '宁德时代', url: 'https://talent.catl.com' },
    ],
  },
  {
    key: 'logistics',
    title: '物流零售快消',
    icon: '📦',
    desc: '物流 + 零售 + 快消 · 17 家',
    companies: [
      { name: '顺丰', url: 'https://campus.sf-express.com' },
      { name: '中通', url: 'https://hr.zto.com' },
      { name: '圆通', url: 'https://www.yto.net.cn' },
      { name: '韵达', url: 'https://www.yundaex.com' },
      { name: '中国邮政', url: 'https://www.chinapost.com.cn' },
      { name: '永辉', url: 'https://www.yonghui.com.cn' },
      { name: '苏宁易购', url: 'https://campus.suning.cn/rps-campus/' },
      { name: '华润万家', url: 'https://www.crv.com.cn' },
      { name: '农夫山泉', url: 'https://www.nongfushanquan.com' },
      { name: '伊利', url: 'https://www.yili.com' },
      { name: '蒙牛', url: 'https://www.mengniu.com.cn' },
      { name: '娃哈哈', url: 'https://www.wahaha.com.cn' },
      { name: '统一', url: 'https://www.uni-president.com.cn' },
      { name: '海天味业', url: 'https://www.haitian-food.com/recruit' },
      { name: '洽洽食品', url: 'https://www.qiaqiafood.com' },
      { name: '百联集团', url: 'https://www.blgroup.com.cn' },
      { name: '物美', url: 'https://www.wumart.com' },
    ],
  },
  {
    key: 'travel',
    title: '文旅航空交通',
    icon: '✈️',
    desc: '航司 + 铁路 + 文旅 · 12 家',
    companies: [
      { name: '国航', url: 'http://zhaopin.airchina.com.cn' },
      { name: '东航', url: 'https://job.ceair.com' },
      { name: '南航', url: 'https://job.csair.com' },
      { name: '海航', url: 'https://recruitment.hnair.com' },
      { name: '春秋航空', url: 'https://www.springairlines.com' },
      { name: '中国铁路招聘', url: 'https://rczp.china-railway.com.cn' },
      { name: '中旅集团', url: 'https://www.ctg.cn' },
      { name: '华侨城', url: 'https://www.octgroup.com' },
      { name: '万达', url: 'https://www.wanda.cn' },
      { name: '宋城演艺', url: 'https://www.songcn.com/career' },
      { name: '上海机场', url: 'https://www.shairport.com' },
      { name: '首都机场', url: 'https://www.bcia.com.cn' },
    ],
  },
  {
    key: 'medical',
    title: '医药生物',
    icon: '🧬',
    desc: '药企 + 医疗器械 · 13 家',
    companies: [
      { name: '恒瑞医药', url: 'https://www.hengrui.com' },
      { name: '迈瑞医疗', url: 'https://www.mindray.com' },
      { name: '药明康德', url: 'https://www.wuxiapptec.com/careers' },
      { name: '百济神州', url: 'https://www.beigene.cn' },
      { name: '信达生物', url: 'https://www.innoventbio.com/career' },
      { name: '复星医药', url: 'https://www.fosunpharma.com/careers' },
      { name: '云南白药', url: 'https://www.yunnanbaiyao.com.cn' },
      { name: '同仁堂', url: 'https://www.tongrentang.com' },
      { name: '国药集团', url: 'https://www.sinopharm.com' },
      { name: '上药集团', url: 'https://www.sinepharm.com/recruit' },
      { name: '齐鲁制药', url: 'https://www.qilu-pharma.com' },
      { name: '爱尔眼科', url: 'https://www.aierchina.com' },
      { name: '泰格医药', url: 'https://www.tigermed.com' },
    ],
  },
  {
    key: 'platform',
    title: '烟草 & 官方招聘聚合',
    icon: '🏛️',
    desc: '官方招聘聚合平台 · 10 家',
    companies: [
      { name: '中国烟草', url: 'https://www.tobacco.gov.cn' },
      { name: '国聘网', url: 'https://www.iguopin.com' },
      { name: '国家大学生就业服务平台', url: 'https://www.ncss.cn' },
      { name: '中国公共招聘网', url: 'http://job.mohrss.gov.cn' },
      { name: '中智招聘', url: 'https://www.ciicscjob.com' },
      { name: '国资委央企招聘专栏', url: 'http://www.sasac.gov.cn' },
      { name: '中国人才网', url: 'https://www.newjobs.com.cn' },
      { name: '前程无忧国企专区', url: 'https://www.51job.com' },
      { name: '智联招聘央企通道', url: 'https://www.zhaopin.com' },
      { name: '北森招聘入口', url: 'https://www.beisen.com/career' },
    ],
  },
]

const router = useRouter()
const auth = useAuthStore()

const activeCategory = ref<string>('all')
const searchKeyword = ref<string>('')

const totalCount = computed(() => {
  return categories.reduce((sum, c) => sum + c.companies.length, 0)
})

const visibleCategories = computed(() => {
  const kw = searchKeyword.value.trim().toLowerCase()
  const filtered = categories
    .filter((cat) => activeCategory.value === 'all' || cat.key === activeCategory.value)
    .map((cat) => {
      if (!kw) return cat
      const matched = cat.companies.filter(
        (c) => c.name.toLowerCase().includes(kw) || c.url.toLowerCase().includes(kw),
      )
      return { ...cat, companies: matched }
    })
  return filtered.filter((cat) => cat.companies.length > 0)
})

const matchedCount = computed(() => {
  return visibleCategories.value.reduce((sum, c) => sum + c.companies.length, 0)
})

function goBack() {
  if (auth.isLoggedIn) {
    router.push('/workspace')
  } else {
    router.push('/upload')
  }
}

function openLink(url: string) {
  // mailto: 走浏览器默认邮件客户端，其它用新窗口打开
  if (url.startsWith('mailto:')) {
    window.location.href = url
    return
  }
  window.open(url, '_blank', 'noopener,noreferrer')
}

// ----- Right-side floating quick-jump rail（v3 已移除 rail 模板，以下逻辑保留） -----
// Mirrors the on-page category cards. Clicking a rail entry scrolls
// the matching card into view, and the active item is auto-updated
// via IntersectionObserver.（rail 元素已在 v3 适配中移除，observer 后台空跑）
const activeRailCat = ref<string | null>(null)
let catObserver: IntersectionObserver | null = null

function scrollToCategory(catKey: string) {
  const el = document.getElementById(`cj-cat-${catKey}`)
  if (!el) return
  const top = el.getBoundingClientRect().top + window.scrollY - 80
  window.scrollTo({ top, behavior: 'smooth' })
  activeRailCat.value = catKey
}

function setupCatObserver() {
  teardownCatObserver()
  if (visibleCategories.value.length === 0) return
  catObserver = new IntersectionObserver(
    () => updateActiveRailCat(),
    { rootMargin: '-20% 0px -55% 0px', threshold: 0 },
  )
  nextTick(() => {
    document.querySelectorAll<HTMLElement>('[data-cat-card]').forEach((el) => {
      catObserver!.observe(el)
    })
    updateActiveRailCat()
  })
}

function teardownCatObserver() {
  if (catObserver) {
    catObserver.disconnect()
    catObserver = null
  }
}

function updateActiveRailCat() {
  const list = visibleCategories.value
  if (list.length === 0) {
    activeRailCat.value = null
    return
  }
  let bestKey: string | null = null
  let bestTop = Number.NEGATIVE_INFINITY
  for (const c of list) {
    const el = document.getElementById(`cj-cat-${c.key}`)
    if (!el) continue
    const rect = el.getBoundingClientRect()
    if (rect.top < window.innerHeight * 0.4 && rect.top > bestTop) {
      bestTop = rect.top
      bestKey = c.key
    }
  }
  if (!bestKey) {
    const first = list.find((c) => {
      const el = document.getElementById(`cj-cat-${c.key}`)
      return el && el.getBoundingClientRect().top >= 0
    })
    bestKey = first?.key ?? list[0].key
  }
  activeRailCat.value = bestKey
}

// ----- cj-rail collapse toggle (manual, not remembered across page loads) -----
const railCollapsed = ref(true)
function toggleRail() {
  railCollapsed.value = !railCollapsed.value
}

// Reattach observer whenever visible categories change
watch(visibleCategories, async () => {
  await nextTick()
  setupCatObserver()
}, { flush: 'post' })

watch(activeCategory, () => {
  activeRailCat.value = null
})

onMounted(async () => {
  await nextTick()
  setupCatObserver()
  // 默认展示一次「秋招战报」通知栏；用户关闭后写 localStorage，
  // 下次进入不再打扰（除非用户清缓存或勾"再次提醒"）。
  try {
    const dismissed = localStorage.getItem('companyJobs_notice_dismissed_v1')
    if (!dismissed) {
      showNotice.value = true
    }
  } catch {
    /* localStorage 被禁：每次都展示，不影响功能 */
    showNotice.value = true
  }
})

onBeforeUnmount(() => {
  teardownCatObserver()
})

/* ========== 顶部通知栏（秋招战报） ========== */
const showNotice = ref(false)

function dismissNotice() {
  showNotice.value = false
  try {
    localStorage.setItem(
      'companyJobs_notice_dismissed_v1',
      String(Date.now()),
    )
  } catch {
    /* ignore */
  }
}

function goAutumnSource() {
  dismissNotice()
  router.push('/autumn-source')
}

function reopenNotice() {
  showNotice.value = true
}
</script>

<template>
  <PanelShell :hide-header="true" :body-fill="false" :external-scroll="true">
    <!-- ========== 顶部公告按钮行（替代原 PanelShell header-actions） ========== -->
    <div v-if="!showNotice" class="cj-head">
      <button
        class="cj-notice-chip"
        type="button"
        title="再次查看秋招公告"
        @click="reopenNotice"
      >
        <span aria-hidden="true">📣</span>
        <span>公告</span>
      </button>
    </div>

    <!-- ========== SEARCH + FILTER ========== -->
    <section class="cj-search reveal">
      <div class="cj-search-row">
        <input
          v-model="searchKeyword"
          type="text"
          placeholder="搜索公司名或网址关键字"
          class="cj-search-input"
        />
        <!-- <span class="cj-search-hint mono-tag">
          命中 <b>{{ matchedCount }}</b> / {{ totalCount }}
        </span> -->
      </div>

      <div class="cj-cat-bar">
        <button
          class="cj-cat-pill"
          :class="{ 'is-active': activeCategory === 'all' }"
          @click="activeCategory = 'all'"
        >
          全部 · {{ totalCount }}
        </button>
        <button
          v-for="cat in categories"
          :key="cat.key"
          class="cj-cat-pill"
          :class="{ 'is-active': activeCategory === cat.key }"
          @click="activeCategory = cat.key"
        >
          {{ cat.title }} · {{ cat.companies.length }}
        </button>
      </div>
    </section>

    <!-- ========== COMPANY LIST ========== -->
    <section v-if="visibleCategories.length === 0" class="cj-empty">
      <p class="font-display cj-empty-t">没有匹配的公司</p>
      <p class="mono-tag">换个关键字或分类试试</p>
    </section>

    <section v-else class="cj-list">
      <article
        v-for="cat in visibleCategories"
        :key="cat.key"
        :id="`cj-cat-${cat.key}`"
        :data-cat-card="cat.key"
        class="cj-card sticker-sm"
      >
        <header class="cj-card-head">
          <div class="cj-card-ico">{{ cat.icon }}</div>
          <div class="cj-card-title">
            <span class="cj-card-ix mono-tag-accent mono-tag">§ {{ cat.key.toUpperCase() }}</span>
            <h2 class="font-display cj-card-name">{{ cat.title }}</h2>
            <p class="mono-tag cj-card-desc">{{ cat.desc }} · {{ cat.companies.length }} 家</p>
          </div>
          <div class="cj-card-stat">
            <span class="big-num cj-card-num">{{ cat.companies.length }}<sup>家</sup></span>
          </div>
        </header>

        <ul class="cj-grid">
          <li v-for="company in cat.companies" :key="company.name + company.url">
            <button
              type="button"
              class="cj-co"
              @click="openLink(company.url)"
            >
              <div class="cj-co-main">
                <div class="cj-co-name">{{ company.name }}</div>
                <div class="cj-co-url font-mono">
                  {{ company.url.replace(/^https?:\/\//, '').replace(/^mailto:/, '') }}
                </div>
              </div>
              <span class="cj-co-arrow">→</span>
            </button>
          </li>
        </ul>
      </article>
    </section>

    <!-- ========== 秋招战报 · 弹窗（纸色 Modal） ========== -->
    <Teleport to="body">
      <Transition name="cj-modal">
        <div
          v-if="showNotice"
          class="cj-modal-mask"
          role="dialog"
          aria-modal="true"
          aria-labelledby="cj-notice-title"
          @click.self="dismissNotice"
        >
          <article class="cj-modal">
            <!-- 纸面切口 / 角标 -->
            <div class="cj-modal-corner cj-modal-corner-tl" aria-hidden="true"></div>
            <div class="cj-modal-corner cj-modal-corner-tr" aria-hidden="true"></div>
            <div class="cj-modal-corner cj-modal-corner-bl" aria-hidden="true"></div>
            <div class="cj-modal-corner cj-modal-corner-br" aria-hidden="true"></div>

            <!-- 头部：编号 / 标题 / 关闭 -->
            <header class="cj-modal-head">
              <div class="cj-modal-head-left">
                <div class="cj-modal-eyebrow">
                  <span class="cj-modal-eyebrow-slash">/</span>
                  <span class="mono-tag mono-tag-accent">秋招信息源</span>
                  <span class="mono-tag">2026 / 07 通知</span>
                </div>
                <h2 id="cj-notice-title" class="cj-modal-title font-display">
                  秋 招 信 息 源
                </h2>
                <p class="cj-modal-subtitle mono-tag">
                  FRESUME · 2026 · 7 · 秋招提前批进行中 · 每日更新
                </p>
              </div>
              <button
                class="cj-modal-close"
                type="button"
                aria-label="关闭"
                @click="dismissNotice"
              >
                ✕
              </button>
            </header>

            <!-- 主体：左 70% 内容 / 右 30% 数据条 -->
            <div class="cj-modal-body">
              <div class="cj-modal-content">
                <p class="cj-modal-lead">
                  <span class="cj-modal-pill">27 届秋招提前批</span>
                  已开启，我们为你实时聚合各厂招聘信息。
                </p>

                <p class="cj-modal-text">
                  每日更新<strong class="cj-modal-strong">大厂官方招聘截图</strong> +
                  <strong class="cj-modal-strong">直达投递链接</strong>，
                  <span class="cj-modal-hl">一键跳转官网</span>，不再满网搜寻。
                </p>

                <p class="cj-modal-text cj-modal-pain">
                  从此不再<span class="cj-modal-strike">满网搜 JD</span>、
                  <span class="cj-modal-strike">纠结方向</span>、
                  <span class="cj-modal-strike">错过 deadline</span>。
                </p>

                <!-- 功能亮点 -->
                <div class="cj-modal-roadmap">
                  <div class="cj-modal-roadmap-head">
                    <span class="mono-tag mono-tag-accent">功能亮点</span>
                    <span class="mono-tag">截图 · 链接 · 截止日</span>
                  </div>
                  <ol class="cj-modal-steps">
                    <li>
                      <span class="cj-modal-step-ix mono-tag">01</span>
                      <div>
                        <h4>截图直击</h4>
                        <p>官方招聘页面截图，一眼看清岗位要求</p>
                      </div>
                    </li>
                    <li>
                      <span class="cj-modal-step-ix mono-tag">02</span>
                      <div>
                        <h4>直达投递</h4>
                        <p>点击卡片直达官网投递入口，无需中转</p>
                      </div>
                    </li>
                    <li>
                      <span class="cj-modal-step-ix mono-tag">03</span>
                      <div>
                        <h4>截止提醒</h4>
                        <p>标注截止日期，即将到期的优先展示</p>
                      </div>
                    </li>
                  </ol>
                </div>
              </div>

              <!-- 右侧：统计侧栏 -->
              <aside class="cj-modal-aside">
                <div class="cj-modal-stat">
                  <span class="cj-modal-stat-eyebrow mono-tag">收录状态</span>
                  <span class="cj-modal-stat-num font-display">{{ totalCount }}</span>
                  <span class="cj-modal-stat-meta mono-tag">持续更新中</span>
                </div>
                <div class="cj-modal-stat cj-modal-stat-warm">
                  <span class="cj-modal-stat-eyebrow mono-tag">当前阶段</span>
                  <span class="cj-modal-stat-num-sm font-display">提前批</span>
                  <span class="cj-modal-stat-meta mono-tag">8 月正式批开启</span>
                </div>
                <div class="cj-modal-tip">
                  <span class="mono-tag mono-tag-accent">TIP</span>
                  <p>
                    进入下方公司列表前，<strong>建议先完成驾驶舱里的简历分析</strong>，
                    后续个性化推荐将直接读取你的画像。
                  </p>
                </div>
              </aside>
            </div>

            <!-- 底部：操作 -->
            <footer class="cj-modal-foot">
              <div class="cj-modal-foot-left mono-tag">
                本次提醒会在浏览器中记录一次 · 再次进入不再打扰
              </div>
              <div class="cj-modal-foot-right">
                <button
                  type="button"
                  class="btn btn-ghost"
                  @click="dismissNotice"
                >
                  <span>我知道了</span>
                </button>
                <button
                  type="button"
                  class="btn"
                  @click="goAutumnSource"
                >
                  <span>查看秋招信息源</span>
                  <span class="arrow">→</span>
                </button>
              </div>
            </footer>
          </article>
        </div>
      </Transition>
    </Teleport>
  </PanelShell>
</template>

<style scoped>
/* ============================================================
   顶部公告按钮行（替代原 PanelShell header-actions）
   ============================================================ */
.cj-head {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  margin-bottom: 14px;
}

.cj-notice-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 12px;
  border: 1px solid var(--accent);
  border-radius: 999px;
  background: var(--accent);
  color: #fff;
  font-family: var(--font-mono);
  font-size: 10.5px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  font-weight: 700;
  cursor: pointer;
  transition: background .18s, color .18s, border-color .18s, transform .18s;
}
.cj-notice-chip:hover {
  background: var(--ink);
  border-color: var(--ink);
  color: var(--bg);
  transform: translate(-1px, -1px);
}

/* ============================================================
   SEARCH + FILTER
   ============================================================ */
.cj-search { margin-bottom: 32px; }
.cj-search-row {
  display: flex;
  align-items: center;
  gap: 16px;
  margin-bottom: 18px;
}
.cj-search-input {
  flex: 1;
  min-width: 0;
  background: transparent;
  border: none;
  border-bottom: 1px solid var(--line);
  outline: none;
  font-family: var(--font-body);
  font-size: 14px;
  color: var(--ink);
  padding: 8px 2px;
  transition: border-color .2s;
}
.cj-search-input:focus { border-bottom-color: var(--ink); }
.cj-search-input::placeholder { color: var(--muted); }
.cj-search-hint {
  white-space: nowrap;
  font-size: 11px;
  color: var(--muted);
}
.cj-search-hint b { font-weight: 700; color: var(--accent); }

.cj-cat-bar { display: flex; flex-wrap: wrap; gap: 8px; }
.cj-cat-pill {
  display: inline-flex;
  align-items: center;
  padding: 6px 14px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: var(--bg);
  font-family: var(--font-body);
  font-size: 13px;
  font-weight: 500;
  color: var(--muted);
  cursor: pointer;
  transition: background .2s, color .2s, border-color .2s;
}
.cj-cat-pill:hover {
  color: var(--ink);
  border-color: var(--ink);
}
.cj-cat-pill.is-active {
  background: var(--ink);
  color: var(--bg);
  border-color: var(--ink);
}

/* ============================================================
   COMPANY LIST / CARDS
   ============================================================ */
.cj-list {
  display: flex;
  flex-direction: column;
  gap: 40px;
  margin-bottom: 24px;
}
.cj-card {
  padding: 28px 28px 24px;
  background: var(--bg);
}
.cj-card-head {
  display: grid;
  grid-template-columns: auto 1fr auto;
  gap: 20px;
  align-items: center;
  padding-bottom: 18px;
  margin-bottom: 22px;
  border-bottom: 1px solid var(--line);
}
.cj-card-ico {
  width: 52px; height: 52px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 26px;
  border: 1px solid var(--ink);
  border-radius: 50%;
  background: var(--bg);
}
.cj-card-title { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.cj-card-ix { display: inline-block; }
.cj-card-name {
  font-size: 24px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--ink);
  margin: 0;
}
.cj-card-desc { color: var(--muted); }
.cj-card-num {
  font-size: 32px;
  font-weight: 600;
  letter-spacing: -0.03em;
}

.cj-grid {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 10px;
}
.cj-grid li { list-style: none; }
.cj-co {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 16px;
  background: var(--bg);
  border: 1px solid var(--line);
  border-radius: 6px;
  cursor: pointer;
  text-align: left;
  transition: background .2s, color .2s, border-color .2s, transform .2s, box-shadow .2s;
}
.cj-co:hover {
  background: var(--ink);
  color: var(--bg);
  border-color: var(--ink);
  transform: translateY(-2px);
  box-shadow: 6px 6px 0 var(--ink);
}
.cj-co:hover .cj-co-arrow { color: var(--accent); }
.cj-co:hover .cj-co-url { color: rgba(232, 225, 210, .55); }
.cj-co-main { min-width: 0; flex: 1; }
.cj-co-name {
  font-family: var(--font-body);
  font-size: 14px;
  font-weight: 600;
  letter-spacing: -0.005em;
  color: var(--ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  margin-bottom: 4px;
  transition: color .2s;
}
.cj-co:hover .cj-co-name { color: var(--bg); }
.cj-co-url {
  font-size: 10.5px;
  letter-spacing: 0.04em;
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  transition: color .2s;
}
.cj-co-arrow {
  flex-shrink: 0;
  font-family: var(--font-display);
  font-size: 16px;
  color: var(--muted);
  transition: color .2s;
}

/* — empty — */
.cj-empty {
  text-align: center;
  padding: 64px 20px;
  border: 1px dashed var(--line);
  border-radius: 8px;
  margin-bottom: 24px;
}
.cj-empty-t {
  font-size: 26px;
  font-weight: 500;
  color: var(--ink);
  margin-bottom: 8px;
}

/* ============================================================
   秋招战报 · 弹窗（纸色 Modal）—— 完整保留自 v2
   —— 与 globals.css 纸面色板保持一致：bg / ink / accent
   ============================================================ */

/* —— 蒙层 —— */
.cj-modal-mask {
  position: fixed;
  inset: 0;
  z-index: 100;
  background: rgba(10, 14, 26, 0.55);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  backdrop-filter: blur(2px);
  -webkit-backdrop-filter: blur(2px);
}

/* —— 弹窗主体（纸面）—— */
.cj-modal {
  position: relative;
  width: 100%;
  max-width: 820px;
  max-height: calc(100vh - 48px);
  overflow-y: auto;
  background: var(--bg);
  color: var(--ink);
  border: 1px solid var(--ink);
  box-shadow: 8px 8px 0 var(--ink);
  /* 纸面纹理 */
  background-image:
    radial-gradient(900px 380px at 95% -10%, rgba(230, 74, 31, .08), transparent 60%),
    radial-gradient(700px 320px at -10% 110%, rgba(14, 124, 102, .06), transparent 60%),
    url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='220' height='220'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2' stitchTiles='stitch'/><feColorMatrix values='0 0 0 0 0.05  0 0 0 0 0.05  0 0 0 0 0.05  0 0 0 0 0.5 0'/></filter><rect width='100%25' height='100%25' filter='url(%23n)' opacity='.18'/></svg>");
}

/* —— 四角「对位」标线 —— */
.cj-modal-corner {
  position: absolute;
  width: 16px;
  height: 16px;
  border-color: var(--accent);
  border-style: solid;
  border-width: 0;
}
.cj-modal-corner-tl { top: 10px;    left: 10px;    border-top-width: 1px;    border-left-width: 1px; }
.cj-modal-corner-tr { top: 10px;    right: 10px;   border-top-width: 1px;    border-right-width: 1px; }
.cj-modal-corner-bl { bottom: 10px; left: 10px;    border-bottom-width: 1px; border-left-width: 1px; }
.cj-modal-corner-br { bottom: 10px; right: 10px;   border-bottom-width: 1px; border-right-width: 1px; }

/* —— 头部 —— */
.cj-modal-head {
  position: relative;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 24px;
  padding: 36px 40px 24px;
  border-bottom: 1px solid var(--line);
}
.cj-modal-head-left { min-width: 0; }
.cj-modal-eyebrow {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}
.cj-modal-eyebrow-slash {
  font-family: var(--font-mono);
  color: var(--accent);
  font-weight: 700;
  font-size: 18px;
  line-height: 1;
}
.cj-modal-title {
  margin: 0 0 6px;
  font-size: 42px;
  font-weight: 700;
  letter-spacing: 0.18em;
  line-height: 1.1;
  color: var(--ink);
}
.cj-modal-subtitle {
  color: var(--muted);
  margin: 0;
}
.cj-modal-close {
  flex-shrink: 0;
  width: 40px;
  height: 40px;
  border: 1px solid var(--ink);
  background: var(--bg);
  color: var(--ink);
  cursor: pointer;
  font-size: 16px;
  font-family: var(--font-mono);
  transition: background .2s, color .2s, transform .2s;
}
.cj-modal-close:hover {
  background: var(--ink);
  color: var(--bg);
  transform: rotate(90deg);
}

/* —— 主体两栏 —— */
.cj-modal-body {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 220px;
  gap: 0;
}
.cj-modal-content {
  padding: 28px 40px 24px;
  border-right: 1px solid var(--line);
}
.cj-modal-aside {
  padding: 28px 28px 24px;
  display: flex;
  flex-direction: column;
  gap: 16px;
  background: var(--bg-deep);
}

@media (max-width: 760px) {
  .cj-modal-body { grid-template-columns: 1fr; }
  .cj-modal-content { border-right: 0; border-bottom: 1px solid var(--line); }
  .cj-modal-head { padding: 28px 24px 20px; }
  .cj-modal-content { padding: 24px; }
  .cj-modal-aside { padding: 24px; }
  .cj-modal-title { font-size: 32px; letter-spacing: 0.14em; }
}

/* —— 正文排版 —— */
.cj-modal-lead {
  font-size: 16px;
  line-height: 1.85;
  color: var(--ink);
  margin: 0 0 18px;
  font-weight: 500;
}
.cj-modal-text {
  font-size: 14px;
  line-height: 1.9;
  color: var(--ink-soft);
  margin: 0 0 14px;
}
.cj-modal-pain {
  margin-top: 18px;
  padding-top: 18px;
  border-top: 1px dashed var(--line);
}
.cj-modal-strong {
  color: var(--ink);
  font-weight: 700;
  border-bottom: 1px solid var(--accent);
  padding-bottom: 1px;
}
.cj-modal-hl {
  color: var(--accent);
  font-weight: 600;
  font-style: normal;
}
.cj-modal-strike {
  color: var(--muted);
  text-decoration: line-through;
  text-decoration-color: var(--accent);
  text-decoration-thickness: 1.5px;
  font-style: normal;
}
.cj-modal-pill {
  display: inline-block;
  padding: 1px 8px;
  margin: 0 2px;
  font-size: 13px;
  font-weight: 600;
  color: var(--bg);
  background: var(--accent);
  border-radius: 2px;
  letter-spacing: 0.02em;
}

/* —— 路线图 —— */
.cj-modal-roadmap {
  margin-top: 24px;
  padding-top: 22px;
  border-top: 1px solid var(--line);
}
.cj-modal-roadmap-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 14px;
}
.cj-modal-steps {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 0;
}
.cj-modal-steps li {
  display: grid;
  grid-template-columns: 60px 1fr;
  gap: 14px;
  align-items: start;
  padding: 14px 0;
  border-top: 1px solid var(--line-soft);
}
.cj-modal-steps li:first-child { border-top: 0; padding-top: 0; }
.cj-modal-step-ix {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  align-self: start;
  margin-top: 2px;
  padding: 4px 8px;
  border: 1px solid var(--ink);
  color: var(--ink);
  font-weight: 600;
  letter-spacing: 0.18em;
  background: var(--bg);
}
.cj-modal-steps h4 {
  margin: 0 0 4px;
  font-size: 15px;
  font-weight: 700;
  color: var(--ink);
  letter-spacing: 0.02em;
}
.cj-modal-steps p {
  margin: 0;
  font-size: 13px;
  color: var(--muted);
  line-height: 1.7;
}

/* —— 侧栏统计卡 —— */
.cj-modal-stat {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 16px 14px;
  border: 1px solid var(--ink);
  background: var(--bg);
}
.cj-modal-stat-eyebrow {
  color: var(--muted);
}
.cj-modal-stat-num {
  font-size: 56px;
  line-height: 1;
  font-weight: 700;
  color: var(--ink);
  margin: 2px 0;
}
.cj-modal-stat-num-sm {
  font-size: 22px;
  line-height: 1.1;
  font-weight: 700;
  color: var(--ink);
  margin: 2px 0;
  letter-spacing: 0.04em;
}
.cj-modal-stat-warm {
  background: var(--accent);
  border-color: var(--accent);
}
.cj-modal-stat-warm .cj-modal-stat-eyebrow,
.cj-modal-stat-warm .cj-modal-stat-meta {
  color: var(--bg);
  opacity: 0.85;
}
.cj-modal-stat-warm .cj-modal-stat-num-sm {
  color: var(--bg);
}
.cj-modal-stat-meta {
  color: var(--muted);
}

.cj-modal-tip {
  padding: 14px;
  border: 1px dashed var(--line);
  background: var(--bg);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.cj-modal-tip p {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.75;
  color: var(--ink-soft);
}
.cj-modal-tip strong {
  color: var(--accent);
  font-weight: 700;
}

/* —— 底部操作 —— */
.cj-modal-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  padding: 18px 40px 28px;
  border-top: 1px solid var(--line);
  background: var(--bg);
}
.cj-modal-foot-left {
  color: var(--muted);
  letter-spacing: 0.16em;
  font-size: 10.5px;
}
.cj-modal-foot-right {
  display: flex;
  align-items: center;
  gap: 10px;
}
@media (max-width: 760px) {
  .cj-modal-foot { padding: 18px 24px 24px; }
  .cj-modal-foot-left { width: 100%; }
}

/* —— 进 / 出动画 —— */
.cj-modal-enter-active,
.cj-modal-leave-active {
  transition: opacity .26s ease;
}
.cj-modal-enter-active .cj-modal,
.cj-modal-leave-active .cj-modal {
  transition: transform .28s cubic-bezier(.2, .7, .2, 1), opacity .28s ease;
}
.cj-modal-enter-from,
.cj-modal-leave-to {
  opacity: 0;
}
.cj-modal-enter-from .cj-modal,
.cj-modal-leave-to .cj-modal {
  transform: translateY(14px) scale(0.98);
  opacity: 0;
}

/* ============================================================
   响应式：@media (max-width: 600px) 单列回退
   ============================================================ */
@media (max-width: 600px) {
  .cj-search-row {
    flex-wrap: wrap;
  }
  .cj-search-hint {
    width: 100%;
  }
  .cj-cat-pill {
    padding: 5px 10px;
    font-size: 12px;
  }
  .cj-card {
    padding: 20px 16px 18px;
  }
  .cj-card-head {
    grid-template-columns: auto 1fr;
    gap: 14px;
  }
  .cj-card-stat {
    grid-column: 1 / -1;
  }
  .cj-card-name {
    font-size: 20px;
  }
  .cj-grid {
    grid-template-columns: 1fr;
  }
}

@media (prefers-reduced-motion: reduce) {
  .cj-co,
  .cj-cat-pill,
  .cj-notice-chip {
    transition: none;
  }
}
</style>
