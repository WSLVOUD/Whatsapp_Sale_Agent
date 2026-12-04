/* CustomerState（Phase 34.5）：6003 前端客户状态的唯一所有者。
 *
 * 背景：`selectedCustomer`（原 customer-detail.js 的 let）和 `customers` 列表
 * （原 app.js 的 let）此前是「谁都能赋值」的全局；本模块接管这两个值：
 *
 *  - 读：CustomerState.getSelected() / getList()，或旧代码里的裸变量名；
 *  - 写：CustomerState.setSelected() / setList()，或旧代码里的裸赋值；
 *  - 为了不改 130 处调用点，`window.selectedCustomer` / `window.customers`
 *    以访问器形式暴露，读写都会经过本模块（不再有第二个写入点）。
 *
 * 规则：
 *  - 引用不变时不递增代次，也不广播（避免重复渲染）；
 *  - 订阅者异常不影响其他订阅者，也不影响写入本身；
 *  - 不改变任何客户归属/路由/发送行为，只收敛状态的所有权。
 */
(function () {
  'use strict';

  var selected = null;
  var list = [];
  var selectedGeneration = 0;
  var listGeneration = 0;
  var listeners = [];

  function notify(kind, value) {
    var snapshot = listeners.slice();
    for (var i = 0; i < snapshot.length; i++) {
      try {
        snapshot[i](kind, value);
      } catch (e) {
        if (typeof console !== 'undefined' && console.error) {
          console.error('[CustomerState] 订阅者异常（已忽略）', e);
        }
      }
    }
  }

  function getSelected() {
    return selected;
  }

  function setSelected(customer) {
    var next = customer || null;
    if (next === selected) return selected;
    selected = next;
    selectedGeneration += 1;
    notify('selected', selected);
    return selected;
  }

  function getList() {
    return list;
  }

  function setList(next) {
    var arr = Array.isArray(next) ? next : [];
    if (arr === list) return list;
    list = arr;
    listGeneration += 1;
    notify('list', list);
    return list;
  }

  function subscribe(fn) {
    if (typeof fn !== 'function') return function () {};
    listeners.push(fn);
    return function unsubscribe() {
      var i = listeners.indexOf(fn);
      if (i >= 0) listeners.splice(i, 1);
    };
  }

  function reset() {
    selected = null;
    list = [];
    selectedGeneration = 0;
    listGeneration = 0;
    notify('reset', null);
  }

  function snapshot() {
    return {
      selected: selected,
      list: list,
      selectedGeneration: selectedGeneration,
      listGeneration: listGeneration
    };
  }

  window.CustomerState = {
    getSelected: getSelected,
    setSelected: setSelected,
    getList: getList,
    setList: setList,
    subscribe: subscribe,
    reset: reset,
    snapshot: snapshot,
    get selectedGeneration() { return selectedGeneration; },
    get listGeneration() { return listGeneration; }
  };

  // 兼容别名：旧代码直接读写裸变量名，全部经过唯一所有者。
  try {
    Object.defineProperty(window, 'selectedCustomer', {
      configurable: true,
      enumerable: true,
      get: getSelected,
      set: setSelected
    });
    Object.defineProperty(window, 'customers', {
      configurable: true,
      enumerable: true,
      get: getList,
      set: setList
    });
  } catch (e) {
    if (typeof console !== 'undefined' && console.error) {
      console.error('[CustomerState] 兼容别名安装失败', e);
    }
  }
})();
