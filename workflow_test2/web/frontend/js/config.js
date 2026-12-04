// ===== 配置常量 =====

// 后端 API 与前端由同一个服务提供
const BASE_URL = window.location.origin;

// 聊天记录查询API地址（另一个后端应用）
// Phase 33：端口不再写死。生产 6003 → 6001；隔离测试 6103 → 6101。
// 需要时可用 window.__CHAT_API_PORT__ 覆盖。
// 注意：跨端口请求（6001/6101）**不带 6003 的 token**——它是另一个服务，
// 把本服务的登录凭据发给它会造成凭据越界；这些接口按设计是公开/内网接口。
function resolveChatApiPort(currentPort, override) {
  if (override) return String(override);
  const byPort = { '6003': '6001', '6103': '6101' };
  return byPort[String(currentPort)] || '6001';
}
window.resolveChatApiPort = resolveChatApiPort;

const CHAT_API_PORT = (() => {
  try {
    return resolveChatApiPort(window.location.port, window.__CHAT_API_PORT__);
  } catch (e) {
    return '6001';
  }
})();
const chatApiUrl = new URL(window.location.origin);
chatApiUrl.port = CHAT_API_PORT;
const CHAT_API_BASE = chatApiUrl.origin;

// ===== 名片图：UltraMsg 转存链接 → 我们自己服务器上的图 =====
// UltraMsg 会把我们发过去的图片先下载、再存到它自己的 S3，回调里带回来的是 S3 链接；
// 那个域名在国内连不上，CRM 里名片就显示成空白。这里按哈希换回本地图。
// 需要新增名片时：把图放到 /opt/nginx/images/ 下，再在这里加一行（哈希取 S3 链接最后一段）。
const CARD_LOCAL_MAP = {
  'f0d701dafb97a26503e03e63d285aeda': '/images/sam_business.jpg'
};

// ===== 全局 fetch 拦截：自动给后端 API 请求注入 token =====
// 无需修改 api.js 中的任何调用，所有到 BASE_URL 的请求都会自动带上 token
(function patchFetch() {
  const originalFetch = window.fetch;

  // 后端每次通过鉴权都会下发新 token（滑动续期），这里写回 localStorage。
  // 否则页面开满 8 小时后 token 过期，后续所有接口都会 403。
  function applyRenewedToken(resp) {
    try {
      const fresh = resp.headers.get('x-renewed-token');
      if (fresh) {
        window.__AUTH_TOKEN__ = fresh;
        const raw = localStorage.getItem('auth_token');
        if (raw) {
          const auth = JSON.parse(raw);
          auth.token = fresh;
          const exp = parseInt(resp.headers.get('x-token-exp') || '0', 10);
          auth.expires = exp || (Date.now() + 8 * 3600 * 1000);
          localStorage.setItem('auth_token', JSON.stringify(auth));
        }
      }
    } catch (e) {
      /* 续期失败不影响本次请求 */
    }
    return resp;
  }

  window.fetch = function(url, options = {}) {
    if (typeof url === 'string' && (
      url === BASE_URL || url.startsWith(BASE_URL + '/') || url.startsWith(BASE_URL + '?')
    )) {
      const token = window.__AUTH_TOKEN__;
      if (token) {
        const separator = url.includes('?') ? '&' : '?';
        url = url + separator + 'token=' + encodeURIComponent(token);
      }
      return originalFetch.call(window, url, options).then(applyRenewedToken);
    }
    return originalFetch.call(window, url, options);
  };
})();

// ===== 登录校验（同步第一道防线） =====
(function checkAuth() {
  const urlParams = new URLSearchParams(window.location.search);
  const urlUser = urlParams.get('user');

  // 从 localStorage 读取登录凭证
  const authRaw = localStorage.getItem('auth_token');
  let authData = null;
  try {
    authData = JSON.parse(authRaw);
  } catch (e) {
    authData = null;
  }

  // 无效的情况：无凭证 / 无token / 已过期 / URL中的user与登录user不匹配（管理员可切换视角，不受URL限制）
  const isValid = authData &&
                  authData.token &&
                  authData.user &&
                  authData.expires > Date.now() &&
                  (!urlUser || urlUser === authData.user || authData.is_admin);

  if (!isValid) {
    // 清除过期/无效凭证
    localStorage.removeItem('auth_token');
    // 跳回登录页
    window.location.href = '/login.html';
    // 阻止后续代码执行
    throw new Error('未登录，跳转至登录页');
  }

  // 通过同步校验，暴露给后续异步验证使用
  window.__AUTH_USER__ = authData.user;
  window.__AUTH_TOKEN__ = authData.token;

  // 管理员视角配置
  window.__IS_ADMIN__ = !!authData.is_admin;
  window.__ACCOUNTS__ = Array.isArray(authData.accounts) ? authData.accounts : [];
  window.__CURRENT_VIEW__ = (authData.is_admin && authData.current_view) ? authData.current_view : authData.user;
})();

// 当前业务员身份（Phase 34.1）
// 只接受登录凭证里的账号，或管理员在本地凭证中设置、且服务端下发的视角账号。
// 不再接受 URL ?user= 参数，也不提供硬编码默认账号——避免前端伪造身份、
// 或在未登录状态下误用别人的命名空间。
const RECIPIENT = window.__CURRENT_VIEW__ || window.__AUTH_USER__ || '';
if (!RECIPIENT) {
  throw new Error('缺少登录账号身份，拒绝加载');
}

// 是否管理员
const IS_ADMIN = !!window.__IS_ADMIN__;
// 普通账号列表 [{name, email_user, instance_id}]
const ACCOUNTS = window.__ACCOUNTS__ || [];
// 当前视角账号名（管理员切视角后 = 所选账号；普通账号 = 自己）
const CURRENT_VIEW = window.__CURRENT_VIEW__ || RECIPIENT;

// 当前视角账号的完整配置（管理员从 accounts 中查找；普通账号用自身配置）
const VIEW_ACCOUNT = (() => {
  if (IS_ADMIN && ACCOUNTS.length > 0) {
    return ACCOUNTS.find(a => a.name === CURRENT_VIEW) || null;
  }
  return null;
})();

// UltraMsg 配置（普通账号从 authData 顶层读取；管理员切视角后从 VIEW_ACCOUNT 读取）
const INSTANCE_ID = (() => {
  try {
    if (VIEW_ACCOUNT) return VIEW_ACCOUNT.instance_id || '';
    const auth = JSON.parse(localStorage.getItem('auth_token') || '{}');
    return auth.instance_id || '';
  } catch (e) { return ''; }
})();
// Phase 9：前端不再持有 UltraMsg token，发送/撤回均由后端按业务员账号解析
const TOKEN = '';

// ===== 客户标签选项配置 =====
const FOLLOW_STATUS_OPTIONS = [
  '重复询盘', '无效', '待确认询盘', '已确认待建立联系', '已联系未回复',
  '成功建立联系', '发送报价', '客户反馈', '订单', '转介绍', '转代理', '已进行联系暂未回复'
];

const STAR_RATING_OPTIONS = ['1星', '2星', '3星', '4星', '5星', '待定', '无效'];

// ===== 状态映射 =====
const STATE_MAP = {
  follow: 0,
  activate: 1,
  pressure: 2,
  deal: 3,
  important: 6,
  notarget: 5
};

const TAB_KEYS = ['follow', 'activate', 'pressure', 'deal', 'important', 'notarget'];

const STATE_LABELS = {
  0: '跟进客户',
  1: '激活客户',
  2: '逼单客户',
  3: '成交客户',
  4: '公海客户',
  5: '无效客户',
  6: '重点客户'
};

// ===== 客户类型标签 =====
const CUSTOMER_TYPE_TAGS = [
  '是否有同行给客户报价', '毫无回应的客户', '破冰秘诀', '正在商量的客户', '对价格不满的客户',
  '正在考虑的客户', '要对比多个商家的客户', '多方比价的客户', '高端客户', '熟人客户', '急于问价格的客户',
  '被坑过不敢买的客户', '抢单秘诀', '一直砍价的客户', '预算不足的客户', '建立不起信任的客户',
  '成交后拖款的客户', '逼单秘诀', '被介绍去别家的客户'
];

// 成交客户专用：成交感谢标签
const DEAL_THANKS_TAGS = ['感谢信', '品类拓展', '裂变转介绍'];

// ===== 公海查询业务员列表 =====
const PUBLIC_SEA_RECIPIENTS = [
  'elian.zhu',
  'johnny',
  'ethan.dai',
  'anna.yang',
  'flori.fan',
  'jasper.xu'
];