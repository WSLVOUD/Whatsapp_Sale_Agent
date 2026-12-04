/* TaskRegistry：前端定时任务的唯一登记与调度入口（Phase 33 建立，Phase 34.2 加固）。
 *
 * Phase 34.2 增加的生命周期语义：
 *  - enabled：任务是否被允许运行。stop(name) 会清除定时器并置 disabled；
 *  - generation：每次 start/stop/stopAll 递增；异步任务可通过 ctx.isCurrent()
 *    判断自己返回时是否仍然属于当前生命周期（避免更新已销毁/已停止的 UI）；
 *  - 页面恢复可见只触发 enabled 且仍在调度的任务，不会复活已 stop 的任务；
 *  - 手动 trigger 不绕过 disabled；需要强制执行时必须使用 triggerForced() 明确表达。
 *
 * 不改变任何任务的执行周期与业务触发时机。
 */
(function () {
  function createRegistry(doc, win) {
    var tasks = new Map();
    var started = false;
    var visibilityBound = false;

    function normalize(spec) {
      return {
        intervalMs: Math.max(1000, Number(spec.intervalMs) || 30000),
        pauseWhenHidden: spec.pauseWhenHidden !== false,
        catchUpOnVisible: spec.catchUpOnVisible !== false,
        immediate: !!spec.immediate,
        run: spec.run,
      };
    }

    function register(name, spec) {
      if (!name || typeof name !== 'string') throw new TypeError('task name required');
      if (!spec || typeof spec.run !== 'function') throw new TypeError('task run() required');
      if (tasks.has(name)) return tasks.get(name).meta;   // 幂等注册
      var cfg = normalize(spec);
      tasks.set(name, {
        name: name,
        cfg: cfg,
        meta: {
          name: name,
          intervalMs: cfg.intervalMs,
          pauseWhenHidden: cfg.pauseWhenHidden,
          catchUpOnVisible: cfg.catchUpOnVisible,
          immediate: cfg.immediate,
        },
        timer: null,
        enabled: true,
        running: false,
        generation: 0,
        runs: 0,
        skippedBusy: 0,
        skippedHidden: 0,
        skippedDisabled: 0,
        staleResults: 0,
        errors: 0,
        lastError: null,
        lastRunAt: 0,
      });
      return tasks.get(name).meta;
    }

    function shouldSkip(task, forced) {
      if (!task.enabled && !forced) {
        task.skippedDisabled += 1;
        return true;
      }
      if (task.cfg.pauseWhenHidden && doc && doc.hidden) {
        task.skippedHidden += 1;
        return true;
      }
      if (task.running) {
        task.skippedBusy += 1;
        return true;
      }
      return false;
    }

    function invoke(task, forced) {
      if (!started && !forced) return Promise.resolve('not-started');
      if (shouldSkip(task, forced)) return Promise.resolve(task.enabled ? 'skipped' : 'disabled');
      var generation = task.generation;
      var running = true;
      var ctx = {
        name: task.name,
        generation: generation,
        forced: !!forced,
        isCurrent: function () {
          return running && started && task.generation === generation
            && (task.enabled || !!forced);
        },
      };
      task.running = true;
      task.runs += 1;
      task.lastRunAt = Date.now();
      var out;
      try {
        out = task.cfg.run(ctx);
      } catch (err) {
        task.errors += 1;
        task.lastError = String((err && err.message) || err);
        task.running = false;
        return Promise.resolve('error');
      }
      return Promise.resolve(out).catch(function (err) {
        task.errors += 1;
        task.lastError = String((err && err.message) || err);
      }).then(function () {
        if (!ctx.isCurrent()) task.staleResults += 1;
        task.running = false;
        return ctx.isCurrent() ? 'done' : 'stale';
      });
    }

    function trigger(name) {
      var task = tasks.get(name);
      if (!task) return Promise.resolve('unknown');
      return invoke(task, false);
    }

    /** 明确强制触发：仅用于业务契约允许的场景（例如“立即刷新”按钮）。 */
    function triggerForced(name) {
      var task = tasks.get(name);
      if (!task) return Promise.resolve('unknown');
      return invoke(task, true);
    }

    function schedule(task) {
      if (!started || !task.enabled || task.timer) return;
      task.timer = setInterval(function () { trigger(task.name); }, task.cfg.intervalMs);
      if (task.cfg.immediate) trigger(task.name);
    }

    function startAll() {
      started = true;
      tasks.forEach(function (task) {
        task.enabled = true;          // 显式应用启动：重新允许所有任务
        task.generation += 1;
        schedule(task);
      });
      if (!visibilityBound && doc && typeof doc.addEventListener === 'function') {
        visibilityBound = true;
        doc.addEventListener('visibilitychange', onVisibility);
      }
      return true;
    }

    function onVisibility() {
      if (!doc || doc.hidden || !started) return;
      tasks.forEach(function (task) {
        // 只考虑仍在调度、未被 stop 的任务
        if (!task.enabled || !task.timer) return;
        if (task.cfg.catchUpOnVisible) trigger(task.name);
      });
    }

    function stopAll() {
      started = false;
      tasks.forEach(function (task) {
        if (task.timer) { clearInterval(task.timer); task.timer = null; }
        task.enabled = false;
        task.generation += 1;
      });
      if (visibilityBound && doc && typeof doc.removeEventListener === 'function') {
        doc.removeEventListener('visibilitychange', onVisibility);
        visibilityBound = false;
      }
    }

    function start(name) {
      var task = tasks.get(name);
      if (!task) return false;
      task.enabled = true;
      task.generation += 1;
      schedule(task);
      return true;
    }

    function stop(name) {
      var task = tasks.get(name);
      if (!task) return false;
      if (task.timer) { clearInterval(task.timer); task.timer = null; }
      task.enabled = false;
      task.generation += 1;
      return true;
    }

    function isEnabled(name) {
      var task = tasks.get(name);
      return !!(task && task.enabled);
    }

    function snapshot() {
      var out = [];
      tasks.forEach(function (task) {
        out.push(Object.assign({}, task.meta, {
          enabled: task.enabled,
          running: task.running,
          scheduled: !!task.timer,
          generation: task.generation,
          runs: task.runs,
          skippedBusy: task.skippedBusy,
          skippedHidden: task.skippedHidden,
          skippedDisabled: task.skippedDisabled,
          staleResults: task.staleResults,
          errors: task.errors,
          lastError: task.lastError,
          lastRunAt: task.lastRunAt,
        }));
      });
      return out;
    }

    return {
      register: register,
      trigger: trigger,
      triggerForced: triggerForced,
      startAll: startAll,
      stopAll: stopAll,
      start: start,
      stop: stop,
      isEnabled: isEnabled,
      snapshot: snapshot,
      get started() { return started; },
      get size() { return tasks.size; },
    };
  }

  window.TaskRegistry = { create: createRegistry };
  window.AppTasks = createRegistry(document, window);
})();
