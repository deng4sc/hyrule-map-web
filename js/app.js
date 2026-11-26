/* ============================================================
   《塞尔达旷野之息》互动地图
   纯前端、零联网依赖，瓦片本地优先（在线源可选，需自行配置）
   ============================================================ */
(function () {
  "use strict";

  var D = window.MAP_DATA;
  if (!D) { document.body.innerHTML = "<p style='padding:40px;color:#fff'>数据未加载：请确认 data/map-data.js 存在。</p>"; return; }

  var META     = D.meta;
  var CATS     = D.cats;
  var NAMES    = D.names;
  var ENS      = D.ens;
  var DESCS    = D.descs;
  var MARKERS  = D.markers;

  /* ----------------------------------------------------------
     图标：内联 SVG symbol
     以前用图标字体，16px 的标记点上字形糊成一团，颜色也只能靠彩色圆底区分。
     现在把 fonts/icomoon.woff 的字形导出成路径（scripts/build_icons.py），
     标记、分类面板、搜索结果共用同一套，可按分类着色并加描边。
     ---------------------------------------------------------- */
  var ICONS = window.ZM_ICONS || {};
  var ICON_ALIAS = {
    BotW_Cooking: "BotW_Cooking_Pot",
    BotW_Goddess: "BotW_Goddess_Statue",
  };

  (function mountIconSymbols() {
    var body = "";
    Object.keys(ICONS).forEach(function (k) {
      body += '<symbol id="ico-' + k + '" viewBox="0 0 100 100">' + ICONS[k] + "</symbol>";
    });
    var host = document.createElement("div");
    host.id = "iconDefs";
    host.setAttribute("aria-hidden", "true");
    host.innerHTML = '<svg xmlns="http://www.w3.org/2000/svg"><defs>' + body + "</defs></svg>";
    document.body.insertBefore(host, document.body.firstChild);
  })();

  function iconSvg(icon, cls) {
    var k = ICON_ALIAS[icon] || icon;
    if (!ICONS[k]) return "";
    return '<svg class="' + (cls || "glyph") + '" viewBox="0 0 100 100" aria-hidden="true">' +
      '<use href="#ico-' + k + '"></use></svg>';
  }

  var TILE_LOCAL  = META.tileURL ? "tiles/" + META.tileURL + "/{z}_{x}_{y}." + META.tileExt : "";
  var TILE_ONLINE = window.MAP_TILE_ONLINE || "";
  var STORE_KEY   = "botw-map-collected-v1";
  var VISIBLE_LIMIT = 700;   // 超过该数量改用聚合渲染

  /* ----------------------------------------------------------
     0. 预处理
     ---------------------------------------------------------- */
  var byCat = CATS.map(function () { return []; });
  var catChildren = CATS.map(function () { return []; });
  CATS.forEach(function (c, i) {
    if (c.parent !== null && c.parent !== undefined) catChildren[c.parent].push(i);
  });

  var points = MARKERS.map(function (m) {
    return { id: m[0], cat: m[1], name: m[2], lat: m[4], lng: m[3], desc: m[5], flags: m[6] };
  });
  points.forEach(function (p) { byCat[p.cat].push(p); });

  // 分类的「含子类」标记数与后代列表
  var catTotal = CATS.map(function () { return 0; });
  var catDescendants = CATS.map(function () { return []; });
  (function computeTotals() {
    // 拓扑后序：子类必须先于父类结算
    var order = [];
    function post(i) {
      catChildren[i].forEach(post);
      if (order.indexOf(i) < 0) order.push(i);
    }
    CATS.forEach(function (c, i) {
      if (c.parent === null || c.parent === undefined) post(i);
    });
    CATS.forEach(function (_, i) { post(i); });   // 兜底：孤儿分类

    order.forEach(function (i) {
      var t = byCat[i].length;
      var desc = [i];
      catChildren[i].forEach(function (ch) { t += catTotal[ch]; desc = desc.concat(catDescendants[ch]); });
      catTotal[i] = t;
      catDescendants[i] = desc;
    });
  })();

  /* ----------------------------------------------------------
     1. 收集口径：只有「装备」「物品」「敌人」三棵子树下的点能打标。
     地点、神庙、兴趣点是信息点 —— 详情卡只给坐标，进度也不把它们算进分母。
     以前分母把 3938 个点全算上，进度条基本填不满；现在分母是 3446 个可打标点。
     根节点按名字解析，不写死下标（分类表改过好几版）。
     ---------------------------------------------------------- */
  var COLLECT_ROOT_NAMES = ["装备", "物品", "敌人"];
  var ROOT_BY_NAME = {};
  CATS.forEach(function (c, i) {
    if (c.parent === null || c.parent === undefined) ROOT_BY_NAME[c.name] = i;
  });

  var COLLECT_ROOTS = [];
  COLLECT_ROOT_NAMES.forEach(function (n) {
    if (ROOT_BY_NAME[n] !== undefined) COLLECT_ROOTS.push(ROOT_BY_NAME[n]);
  });

  /** 分类 i 是否落在可打标子树里 */
  function isCollectibleCat(i) {
    var cur = i, guard = 0;
    while (cur !== null && cur !== undefined && CATS[cur] && guard++ < 8) {
      if (COLLECT_ROOTS.indexOf(cur) >= 0) return true;
      cur = CATS[cur].parent;
    }
    return false;
  }
  var COLLECTIBLE = CATS.map(function (_, i) { return isCollectibleCat(i); });

  /* ----------------------------------------------------------
     2. 收集状态
     ---------------------------------------------------------- */
  var collected = new Set();
  try {
    var saved = JSON.parse(localStorage.getItem(STORE_KEY) || "[]");
    if (Array.isArray(saved)) saved.forEach(function (id) { collected.add(id); });
  } catch (e) { /* 忽略损坏的存储 */ }

  /* 旧版本的记录里可能存了神庙 / 地点这类信息点。
     不做硬清洗：清掉等于替用户删数据，而且不可逆。这些记录留在本地存储里，
     只是不再进进度分母、详情卡也改成就绪提示，需要时由用户自己清那一条。 */

  function persist() {
    try { localStorage.setItem(STORE_KEY, JSON.stringify(Array.from(collected))); } catch (e) {}
  }

  /* ----------------------------------------------------------
     1b. 血月：一键清除全部敌人标记
     借游戏里「血月让敌人复活」的设定，反向用于清空击杀记录。
     只清敌人子树（ENEMY_IDS），装备 / 物品 / 神庙等记录一律不动。
     根按名字查，不写死下标；后代用上面算好的 catDescendants。
     ---------------------------------------------------------- */
  var ENEMY_ROOT = ROOT_BY_NAME["敌人"] !== undefined ? ROOT_BY_NAME["敌人"] : -1;
  var ENEMY_IDS = new Set();
  if (ENEMY_ROOT >= 0) {
    var enemyCats = new Set(catDescendants[ENEMY_ROOT]);
    points.forEach(function (p) { if (enemyCats.has(p.cat)) ENEMY_IDS.add(p.id); });
  }

  /** 已标记的敌人数量。不看分类勾选——血月清的是全部敌人记录，不是「当前可见的」。 */
  function enemyMarkCount() {
    var n = 0;
    collected.forEach(function (id) { if (ENEMY_IDS.has(id)) n++; });
    return n;
  }

  /** 同步血月按钮：副标题显示敌人标记数，为 0 时置灰 */
  var btnBloodMoon = document.getElementById("btnBloodMoon");
  var bmSub = document.getElementById("bmSub");
  function updateBloodMoonUI() {
    var n = enemyMarkCount();
    if (bmSub) bmSub.textContent = n ? "清除敌人标记 " + n + " 个" : "暂无敌人标记";
    if (btnBloodMoon) {
      btnBloodMoon.classList.toggle("off", n === 0);
      btnBloodMoon.title = n
        ? "将清除全部 " + n + " 条敌人标记，装备与物品的记录不受影响。此操作不可撤销。"
        : "暂无敌人标记";
    }
  }

  /* ----------------------------------------------------------
     2. 地图
     ---------------------------------------------------------- */
  var bounds = L.latLngBounds(
    [META.bounds[0][0], META.bounds[0][1]],
    [META.bounds[1][0], META.bounds[1][1]]
  );

  var map = L.map("map", {
    crs: L.CRS.Simple,
    minZoom: META.minZoom,
    maxZoom: META.maxZoom,
    maxBounds: bounds.pad(0.04),
    maxBoundsViscosity: 0.9,
    zoomControl: false,
    attributionControl: false,
    zoomSnap: 0.25,
    zoomDelta: 0.5,
    wheelPxPerZoomLevel: 120,
    preferCanvas: true,
  });

  L.control.zoom({ position: "bottomright" }).addTo(map);

  /* 回到全图（移动端没有顶栏按钮时尤其需要） */
  var FitControl = L.Control.extend({
    options: { position: "bottomright" },
    onAdd: function () {
      var wrap = L.DomUtil.create("div", "leaflet-control fit-ctrl");
      wrap.innerHTML = '<a href="#" title="回到全图" aria-label="回到全图" role="button">' +
        '<svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" ' +
        'stroke-width="1.4" stroke-linecap="round"><path d="M1 4.5V1h3.5M9.5 1H13v3.5' +
        'M13 9.5V13H9.5M4.5 13H1V9.5"/></svg></a>';
      L.DomEvent.on(wrap, "click", function (e) {
        L.DomEvent.stop(e);
        map.fitBounds(bounds, { padding: [10, 10] });
      });
      return wrap;
    },
  });
  new FitControl().addTo(map);

  /* 本地瓦片；如配置了在线源模板，缺失时自动回退 */
  var Tiles = L.TileLayer.extend({
    createTile: function (coords, done) {
      var tile = document.createElement("img");
      tile.alt = "";
      tile.setAttribute("role", "presentation");

      if (!TILE_LOCAL && !TILE_ONLINE) { done(new Error("no tile source"), tile); return tile; }
      var local = TILE_LOCAL ? L.Util.template(TILE_LOCAL, { z: coords.z, x: coords.x, y: coords.y }) : "";
      var online = TILE_ONLINE ? L.Util.template(TILE_ONLINE, { z: coords.z, x: coords.x, y: coords.y }) : "";

      tile.onload = function () { done(null, tile); };
      tile.onerror = function () {
        if (!online || tile.dataset.fb) { done(new Error("tile missing"), tile); return; }
        tile.dataset.fb = "1";
        tile.src = online;
      };
      tile.src = local || online;
      return tile;
    },
  });

  var tileLayer = new Tiles(TILE_LOCAL, {
    tileSize: META.tileSize,
    minZoom: META.minZoom,
    maxZoom: META.maxZoom,
    minNativeZoom: META.minZoom,
    maxNativeZoom: META.maxZoom,
    noWrap: true,
    keepBuffer: 3,
    updateWhenIdle: false,
    attribution: "",
  }).addTo(map);

  /* ----------------------------------------------------------
     区域边界：游戏内 15 座高塔对应的行政区划轮廓
     数据来自 data/regions.js（游戏世界坐标已换算为地图 lng/lat）。
     地图用的是 canvas 渲染器，所以线宽/配色只能写在 options 里，CSS 管不到。
     先铺一层深色描边、再压红线，浅色地形上也看得清。
     ---------------------------------------------------------- */
  /* 两套边界可以随时比对，用地址栏参数切：
       （默认）borders=game —— 15 个塔域多边形（data/regions-game.js）
       ?borders=fine       —— 细分界线（data/regions.js）
     默认给数据版：坐标直接算出，没有描线带来的抖动与断口。 */
  var BORDER_SRC = (/[?&]borders=(game|fine)/.exec(location.search) || [])[1] || "game";
  var SRC_LINES = BORDER_SRC === "game" ? (window.MAP_REGIONS_GAME || []) : (window.MAP_REGIONS || []);
  var SRC_LABELS = BORDER_SRC === "game"
    ? (window.MAP_REGION_LABELS_GAME || [])
    : (window.MAP_REGION_LABELS || []);

  var regionLayer = L.layerGroup();
  (function buildRegionLines() {
    var rings = SRC_LINES;
    var shapes = [];
    rings.forEach(function (flat) {
      var pts = [];
      for (var i = 0; i + 1 < flat.length; i += 2) pts.push(L.latLng(flat[i + 1], flat[i]));
      if (pts.length > 2) shapes.push(pts);    });
    shapes.forEach(function (pts) {
      L.polyline(pts, {
        color: "#04090e", weight: 4.2, opacity: 0.5,
        lineJoin: "round", lineCap: "round", interactive: false,
      }).addTo(regionLayer);
    });
    shapes.forEach(function (pts) {
      L.polyline(pts, {
        color: "#ff3b30", weight: 1.35, opacity: 0.95,
        lineJoin: "round", lineCap: "round", interactive: false,
      }).addTo(regionLayer);
    });
    regionLayer.addTo(map);
  })();

  /* 15 个分区的中文名。锚点由 build_regions.py 算好（落在本区陆地上、不压标记、
     靠近该区标记分布的重心），这里只负责显示；和边界线共用一个开关。 */
  var regionLabelLayer = L.layerGroup();
  (function buildRegionLabels() {
    var list = SRC_LABELS;
    list.forEach(function (item) {
      var lng = item[0], lat = item[1], name = item[2];
      L.marker([lat, lng], {
        icon: L.divIcon({
          className: "region-label",
          html: "<span>" + name + "</span>",
          iconSize: [0, 0],
        }),
        interactive: false,
        keyboard: false,
        zIndexOffset: -1000,
      }).addTo(regionLabelLayer);
    });
    regionLabelLayer.addTo(map);
  })();

  /* 地区名只在「看得见全貌」的缩放级别显示：再放大就是逐点找东西了，
     名字会被标记图标压住、也挡视线。
     上限定在 3 而不是以前那个 5.5：从 zoom 4 起交给下面的分级地名层，
     两套名字在 4~5 之间会挤在同一块地上互相压字，交接干净比多显示一级更重要。 */
  var LABEL_MAX_ZOOM = 3;
  var regionsOn = true;

  function syncRegionLabels() {
    if (!regionsOn) return;
    var want = map.getZoom() <= LABEL_MAX_ZOOM;
    var has = map.hasLayer(regionLabelLayer);
    if (want && !has) regionLabelLayer.addTo(map);
    if (!want && has) map.removeLayer(regionLabelLayer);
  }
  map.on("zoomend", syncRegionLabels);

  /* ----------------------------------------------------------
     分级地名：随放大逐级出现
     data/place-names.js 里每条是 [lng, lat, 名称, 首次显示的 zoom]。
     层级取自游戏地图自己的 ShowLevel（1/2/4/8 → zoom 2/4/5/7），
     按地图自身的层级标记分级，不是按字数或面积拍的。
     ShowLevel=1 的那 8 个「XX地区」不渲染 —— 它们和上面 15 个塔域名说的是同一块地，
     同一块地画两行字只会互相压住。
     ---------------------------------------------------------- */
  var placeLabelLayer = L.layerGroup();
  var placeTiers = {};              // 起始 zoom → 该层的地名组
  var placesOn = true;

  (function buildPlaceNames() {
    var list = window.MAP_PLACES || [];
    list.forEach(function (p) {
      var z = p[3];
      if (!placeTiers[z]) placeTiers[z] = L.layerGroup();
      L.marker([p[1], p[0]], {
        icon: L.divIcon({
          className: "place-label place-z" + z,
          html: "<span>" + p[2] + "</span>",
          iconSize: [0, 0],
        }),
        interactive: false,
        keyboard: false,
        zIndexOffset: -1500,
      }).addTo(placeTiers[z]);
    });
  })();

  function syncPlaceNames() {
    var z = map.getZoom();
    Object.keys(placeTiers).forEach(function (k) {
      var want = placesOn && z >= +k;
      var has = placeLabelLayer.hasLayer(placeTiers[k]);
      if (want && !has) placeLabelLayer.addLayer(placeTiers[k]);
      if (!want && has) placeLabelLayer.removeLayer(placeTiers[k]);
    });
    var onMap = map.hasLayer(placeLabelLayer);
    if (placesOn && !onMap && Object.keys(placeTiers).length) placeLabelLayer.addTo(map);
    if (!placesOn && onMap) map.removeLayer(placeLabelLayer);
  }
  syncPlaceNames();
  map.on("zoomend", syncPlaceNames);

  function toggleRegions(on) {
    regionsOn = on;
    if (on) {
      regionLayer.addTo(map);
      regionLabelLayer.addTo(map);
      syncRegionLabels();
    } else {
      map.removeLayer(regionLayer);
      map.removeLayer(regionLabelLayer);
    }
  }

  var RegionControl = L.Control.extend({
    options: { position: "bottomright" },
    onAdd: function () {
      var wrap = L.DomUtil.create("div", "leaflet-control region-ctrl on");
      wrap.innerHTML = '<a href="#" role="button" title="显示 / 隐藏区域边界与地区名" aria-label="显示或隐藏区域边界与地区名">' +
        '<svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" ' +
        'stroke-width="1.25" stroke-linejoin="round"><path d="M1.4 4.2l4.4-2.3 4.4 2.3 4.4-2.3v9.9l-4.4 2.3-4.4-2.3-4.4 2.3z"/>' +
        '<path d="M5.8 1.9v9.9M10.2 4.2v9.9"/></svg></a>';
      L.DomEvent.on(wrap, "click", function (e) {
        L.DomEvent.stop(e);
        toggleRegions(wrap.classList.toggle("on"));
      });
      return wrap;
    },
  });
  new RegionControl().addTo(map);

  /* 地名开关。跟边界分开：全图时 15 个塔域名已经够看，地名层要到 zoom 4 才出来；
     放大后名字多了想清屏，单关地名比连红线一起关掉更顺手。 */
  var PlaceControl = L.Control.extend({
    options: { position: "bottomright" },
    onAdd: function () {
      var wrap = L.DomUtil.create("div", "leaflet-control place-ctrl on");
      wrap.innerHTML = '<a href="#" role="button" title="显示 / 隐藏地名（随放大逐级出现）" ' +
        'aria-label="显示或隐藏地名">' +
        '<svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" ' +
        'stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round">' +
        '<path d="M1.6 12.6L5.2 3.4l3.6 9.2"/><path d="M3 9.4h4.4"/>' +
        '<path d="M10.6 4.4v8.2M10.6 7.1c.6-.9 1.4-1.4 2.6-1.4"/></svg></a>';
      L.DomEvent.on(wrap, "click", function (e) {
        L.DomEvent.stop(e);
        placesOn = wrap.classList.toggle("on");
        syncPlaceNames();
      });
      return wrap;
    },
  });
  new PlaceControl().addTo(map);

  /* 地址栏是否已经指定了视口（?z&x&y 或 ?id）。
     指定了就不能让下面的「按视口高度自适应」再覆盖一遍——rAF 一定在本次任务之后才跑，
     而带参处理在本文件末尾同步执行，所以以前每次分享链接都会被自适应拉回全图。 */
  var urlView = (function () {
    var q = new URLSearchParams(location.search);
    return {
      z: parseFloat(q.get("z")),
      x: parseFloat(q.get("x")),
      y: parseFloat(q.get("y")),
      id: parseInt(q.get("id"), 10),
    };
  })();
  var urlHasView = (!!urlView.id && !isNaN(urlView.id)) ||
    (!isNaN(urlView.z) && !isNaN(urlView.x) && !isNaN(urlView.y));

  map.setView(META.center, 4);
  requestAnimationFrame(function () {
    // 视口由地址栏决定时，必须等这一帧再设：脚本执行时容器的真实尺寸还没量到，
    // 早设会把瓦片的像素范围算错，结果就是一屏黑、只有边角一两块瓦片。
    if (urlHasView) {
      map.invalidateSize();
      if (!isNaN(urlView.z) && !isNaN(urlView.x) && !isNaN(urlView.y)) {
        map.setView([urlView.y, urlView.x], urlView.z, { animate: false });
      }
      return;
    }
    // 按视口高度适配：上下填满，横向按需拖动。
    // 比 fitBounds（受宽度牵制）更饱满，桌面与竖屏都适用。
    var worldH = bounds.getNorth() - bounds.getSouth();
    var el = document.getElementById("map");
    var fitH = Math.log2((el.clientHeight || 700) / worldH);
    if (isFinite(fitH)) {
      map.setView(META.center, Math.max(META.minZoom, Math.min(fitH, META.maxZoom)), { animate: false });
    } else {
      map.fitBounds(bounds, { padding: [10, 10], animate: false });
    }
  });

  /* ----------------------------------------------------------
     3. 分类面板
     ---------------------------------------------------------- */
  var treeEl = document.getElementById("catTree");
  var shown = CATS.map(function (c) { return !!c.checked; });
  var collapsed = {};

  function buildTree() {
    var frag = document.createDocumentFragment();
    CATS.forEach(function (c, i) {
      if (c.parent !== null && c.parent !== undefined) return;
      frag.appendChild(buildNode(i));
    });
    treeEl.innerHTML = "";
    treeEl.appendChild(frag);
  }

  function buildNode(i) {
    var c = CATS[i];
    var hasKids = catChildren[i].length > 0;

    var root = document.createElement("div");
    root.className = "cat-root";

    var row = document.createElement("div");
    row.className = "cat-row";
    row.dataset.idx = i;

    var tog = document.createElement("span");
    tog.className = "cat-toggle" + (hasKids ? "" : " leaf");
    tog.textContent = "▼";
    if (collapsed[i]) tog.classList.add("collapsed");

    var ico = document.createElement("span");
    ico.className = "cat-ico";
    ico.style.setProperty("--mk", c.color);
    ico.innerHTML = iconSvg(c.icon);

    var nm = document.createElement("span");
    nm.className = "cat-name";
    nm.textContent = c.name;

    var cnt = document.createElement("span");
    cnt.className = "cat-count";
    cnt.textContent = catTotal[i];

    var chk = document.createElement("span");
    chk.className = "cat-check" + (shown[i] ? " on" : "");

    row.appendChild(tog);
    row.appendChild(ico);
    row.appendChild(nm);
    row.appendChild(cnt);
    row.appendChild(chk);
    root.appendChild(row);

    var kidsEl = null;
    if (hasKids) {
      kidsEl = document.createElement("div");
      kidsEl.className = "cat-children" + (collapsed[i] ? "" : " open");
      catChildren[i].forEach(function (ch) { kidsEl.appendChild(buildNode(ch)); });
      root.appendChild(kidsEl);
    }

    // 点击整行 = 切换显示；点击三角 = 折叠
    row.addEventListener("click", function (e) {
      if (e.target === tog && hasKids) {
        collapsed[i] = !collapsed[i];
        tog.classList.toggle("collapsed", collapsed[i]);
        kidsEl.classList.toggle("open", !collapsed[i]);
        return;
      }
      /* 父项：只要还没全开就先全开，已经全开才全关。
         不按 shown[i] 取反 —— 半选状态下点一下应该「补齐」，而不是「清空」。
         判定只看有标记点的子项，空分类（无数据）不参与。 */
      var kidsWithPts = catChildren[i].filter(function (k) { return catTotal[k] > 0; });
      var allKidsOn = kidsWithPts.length > 0 &&
        kidsWithPts.every(function (k) { return shown[k]; });
      setShown(i, kidsWithPts.length ? !allKidsOn : !shown[i], true);
    });

    if (catTotal[i] === 0) row.classList.add("dimmed");
    return root;
  }

  function setShown(i, val, cascade) {
    shown[i] = val;
    if (cascade) catChildren[i].forEach(function (ch) { setShown(ch, val, true); });
    syncCheckUI();
    scheduleRender();
  }

  function syncCheckUI() {
    treeEl.querySelectorAll(".cat-row").forEach(function (row) {
      var i = +row.dataset.idx;
      var chk = row.querySelector(".cat-check");

      /* 父项的勾选框表示「这一组子项」：
         全开 = 实心勾，部分开启 = 横线，全关 = 空框。
         只统计有标记点的子项 —— 空分类不该把父项拖成半选。
         父项自己若有直属标记点，单独由 shown[i] 控制，不参与勾选语义。 */
      var kids = catChildren[i].filter(function (k) { return catTotal[k] > 0; });
      var selfOn = !!shown[i];
      var someKidOn = kids.some(function (k) { return shown[k]; });
      var allKidOn = kids.length > 0 && kids.every(function (k) { return shown[k]; });

      if (kids.length) {
        chk.classList.toggle("on", allKidOn);
        chk.classList.toggle("partial", !allKidOn && someKidOn);
      } else {
        chk.classList.toggle("on", selfOn);
        chk.classList.remove("partial");
      }

      row.classList.toggle("dimmed", catTotal[i] === 0 || !(selfOn || someKidOn));
    });
    updateProgress();
  }

  /* 某标记是否应当显示。
     只看这个分类自己的开关，不再回溯父级 —— 父级是「分组快捷操作」，
     不是「显示前置条件」。否则只勾一个子项时，父项没勾就等于整组被挡掉，
     必须先把父项打勾、再逐个取消其余子项，完全反直觉。 */
  function catVisible(i) {
    return !!shown[i];
  }

  /* ----------------------------------------------------------
     4. 标记渲染
     ---------------------------------------------------------- */
  var layer = L.layerGroup().addTo(map);
  var renderTimer = null;

  /* 标记过滤：all 全部 / only 仅已标记 / uncollected 仅未标记。
     两档不够用 —— 只有「隐藏已收集」时，收尾阶段想复核清过的点无路可走。 */
  var collectFilter = "all";
  var visibleCount = 0;      // 当前视野内（过滤后）的标记数，筛选状态条要用

  function scheduleRender() {
    if (renderTimer) return;
    renderTimer = requestAnimationFrame(function () { renderTimer = null; doRender(); });
  }

  function doRender() {
    layer.clearLayers();
    var vb = map.getBounds().pad(0.12);
    var z = map.getZoom();
    var visible = [];
    var selId = cur ? cur.id : 0;
    var selPoint = null;

    for (var k = 0; k < points.length; k++) {
      var p = points[k];
      /* 详情卡打开着的那个点单独画，不受分类 / 标记筛选 / 聚合的影响。
         否则缩小到聚合层级时它会并进簇里，用户正看着介绍却找不到图标。 */
      if (p.id === selId) { selPoint = p; continue; }
      if (p.lat < vb.getSouth() || p.lat > vb.getNorth()) continue;
      if (p.lng < vb.getWest()  || p.lng > vb.getEast())  continue;
      if (!catVisible(p.cat)) continue;
      if (collectFilter === "only" && !collected.has(p.id)) continue;
      if (collectFilter === "uncollected" && collected.has(p.id)) continue;
      visible.push(p);
    }

    if (visible.length) {
      if (visible.length > VISIBLE_LIMIT) {
        renderClusters(visible, z);
      } else {
        renderPoints(visible, z);
      }
    }
    if (selPoint) renderSelected(selPoint, z);

    var selInView = selPoint &&
      selPoint.lat >= vb.getSouth() && selPoint.lat <= vb.getNorth() &&
      selPoint.lng >= vb.getWest()  && selPoint.lng <= vb.getEast();
    visibleCount = visible.length + (selInView ? 1 : 0);

    updateProgress();
    updateFilterBar();
  }

  function makeIcon(p, z, selected) {
    var c = CATS[p.cat];
    var size = z >= 7 ? 30 : (z >= 5.5 ? 25 : 20);
    var cls = "mk" + (collected.has(p.id) ? " done" : "") + (selected ? " sel" : "");
    return L.divIcon({
      className: "",
      html: '<span class="' + cls + '" style="--mk:' + c.color + ';width:' + size + 'px;height:' + size +
            'px">' + iconSvg(c.icon) + "</span>",
      iconSize: [size, size],
      iconAnchor: [size / 2, size / 2],
    });
  }

  /* 选中态：加一圈希卡蓝光晕，并单独画在最上层，和周围的聚合簇区分开 */
  function renderSelected(p, z) {
    var mk = L.marker([p.lat, p.lng], {
      icon: makeIcon(p, z, true),
      keyboard: false,
      title: pointLabel(p),
      zIndexOffset: 1200,
    });
    mk.on("click", function () { openDetail(p); });
    layer.addLayer(mk);
  }

  /* 悬停提示：图标放大后仍然只能认出「是哪一类」，落在具体点位上要靠这个名字 */
  function pointLabel(p) {
    return NAMES[p.name] || ENS[p.name] || "";
  }

  function renderPoints(list, z) {
    var frag = [];
    list.forEach(function (p) {
      var mk = L.marker([p.lat, p.lng], {
        icon: makeIcon(p, z),
        riseOnHover: true,
        keyboard: false,
        title: pointLabel(p),
      });
      mk._pid = p.id;
      mk.on("click", function () { openDetail(p); });
      frag.push(mk);
    });
    frag.forEach(function (m) { layer.addLayer(m); });
  }

  function renderClusters(list, z) {
    // 屏幕像素网格聚合：缩放越小，格子越大，簇越少越集中
    var cell = z <= 3 ? 92 : (z <= 5 ? 74 : 62);
    var buckets = Object.create(null);

    list.forEach(function (p) {
      var pt = map.latLngToContainerPoint([p.lat, p.lng]);
      var gx = Math.floor(pt.x / cell), gy = Math.floor(pt.y / cell);
      var key = gx + "," + gy;
      (buckets[key] || (buckets[key] = [])).push(p);
    });

    Object.keys(buckets).forEach(function (key) {
      var arr = buckets[key];
      if (arr.length === 1) {
        var p = arr[0];
        var mk = L.marker([p.lat, p.lng], { icon: makeIcon(p, z), keyboard: false, title: pointLabel(p) });
        mk.on("click", function () { openDetail(p); });
        layer.addLayer(mk);
        return;
      }
      var lat = 0, lng = 0;
      arr.forEach(function (q) { lat += q.lat; lng += q.lng; });
      lat /= arr.length; lng /= arr.length;

      // 簇内主色：取最高频的分类色
      var tally = {};
      arr.forEach(function (q) { tally[q.cat] = (tally[q.cat] || 0) + 1; });
      var topCat = +Object.keys(tally).sort(function (a, b) { return tally[b] - tally[a]; })[0];
      var color = CATS[topCat].color;

      var r = Math.min(34, 15 + Math.sqrt(arr.length) * 2.6);
      var icon = L.divIcon({
        className: "",
        html: '<div class="cluster" style="width:' + r + 'px;height:' + r + 'px;border-color:' + color +
              ';color:' + color + '">' + (arr.length > 999 ? "999+" : arr.length) + "</div>",
        iconSize: [r, r],
        iconAnchor: [r / 2, r / 2],
      });
      var mk = L.marker([lat, lng], { icon: icon, keyboard: false });
      mk.on("click", function () {
        var nb = L.latLngBounds(arr.map(function (q) { return [q.lat, q.lng]; }));
        if (nb.getNorthEast().equals(nb.getSouthWest())) { map.setView(nb.getCenter(), Math.min(8, map.getZoom() + 2)); }
        else map.fitBounds(nb.pad(0.25), { maxZoom: 8 });
      });
      layer.addLayer(mk);
    });
  }

  map.on("moveend", scheduleRender);
  map.on("zoomend", scheduleRender);
  requestAnimationFrame(scheduleRender);

  /* ----------------------------------------------------------
     5. 详情卡
     ---------------------------------------------------------- */
  var detailEl = document.getElementById("detail");
  var cur = null;

  function openDetail(p) {
    cur = p;
    var c = CATS[p.cat];
    var zh = NAMES[p.name] || ENS[p.name];
    var en = ENS[p.name];

    document.getElementById("detailCat").textContent = c.name;
    document.getElementById("detailDot").style.background = c.color;
    document.getElementById("detailName").textContent = zh;
    document.getElementById("detailEn").textContent = en && en !== zh ? en : "";
    document.getElementById("detailCoord").textContent = p.lng.toFixed(1) + ", " + p.lat.toFixed(1);
    document.getElementById("detailId").textContent = "#" + p.id;

    var desc = p.desc >= 0 ? DESCS[p.desc] : "";
    document.getElementById("detailDesc").textContent = desc;

    // 属性标签：把原始数据里的技术字段翻译成玩家能用的话
    var tags = [];
    if (p.flags & 1) tags.push("空中型");
    if (p.flags & 2) tags.push("需搬运");
    if (p.flags & 4) tags.push("隐形");
    var tagEl = document.getElementById("detailTags");
    tagEl.innerHTML = "";
    tags.forEach(function (t) {
      var s = document.createElement("span");
      s.textContent = t;
      if (t === "需搬运") s.className = "warn";
      tagEl.appendChild(s);
    });

    setCollectUI(collected.has(p.id));
    drawShot(p, c.color);

    detailEl.hidden = false;
    scheduleRender();   // 该点转为「选中态」：不参与聚合、也不被筛选挡掉

    // 把地图中心挪到标记，留出详情卡的空间
    var isMobile = window.matchMedia("(max-width: 900px)").matches;
    var offsetX = isMobile ? 0 : 190;
    var offsetY = isMobile ? 90 : 0;
    var target = map.project([p.lat, p.lng], Math.max(map.getZoom(), 6));
    target = target.add(L.point(offsetX, offsetY));
    map.setView(map.unproject(target, Math.max(map.getZoom(), 6)), Math.max(map.getZoom(), 6), { animate: true });
  }

  /** 敌人（怪物）用「击杀」措辞，其它点仍是「收集」；两者共用同一份 collected 记录 */
  function isEnemyPoint(p) {
    return !!(p && ENEMY_IDS.has(p.id));
  }

  /**
   * 详情卡底部按钮的三种形态：
   *   可打标点         → 「标记为已收集 / 已击杀」
   *   信息点           → 收起按钮，改一行说明（地点、神庙、兴趣点不参与进度）
   *   信息点 + 旧记录   → 说明后面挂一个「清除此记录」，让旧数据有出口
   */
  var collectNoteEl = document.getElementById("collectNote");

  function clearLegacyRecord(pid) {
    if (!collected.has(pid)) return;
    collected.delete(pid);
    persist();
    scheduleRender();
    updateBloodMoonUI();
    setCollectUI(false);
    toast("已清除该条旧记录");
  }

  function setCollectUI(isDone) {
    var btn = document.getElementById("btnCollect");
    var label = document.getElementById("collectLabel");

    if (!cur || !COLLECTIBLE[cur.cat]) {
      btn.hidden = true;
      collectNoteEl.hidden = false;
      collectNoteEl.textContent = "";
      var txt = document.createElement("span");
      txt.textContent = "信息点 · 不参与收集进度";
      collectNoteEl.appendChild(txt);
      if (cur && collected.has(cur.id)) {
        var pid = cur.id;
        var clr = document.createElement("button");
        clr.type = "button";
        clr.className = "note-clear";
        clr.textContent = "清除此记录";
        clr.addEventListener("click", function () { clearLegacyRecord(pid); });
        collectNoteEl.appendChild(clr);
      }
      return;
    }

    btn.hidden = false;
    collectNoteEl.hidden = true;
    var enemy = isEnemyPoint(cur);
    btn.classList.toggle("done", isDone);
    label.textContent = enemy
      ? (isDone ? "已击杀 · 点击取消" : "标记为已击杀")
      : (isDone ? "已收集 · 点击取消" : "标记为已收集");
  }

  document.getElementById("btnCollect").addEventListener("click", function () {
    if (!cur || !COLLECTIBLE[cur.cat]) return;
    var enemy = isEnemyPoint(cur);
    var name = NAMES[cur.name] || ENS[cur.name] || "";
    if (collected.has(cur.id)) {
      collected.delete(cur.id);
      toast(enemy ? "已取消击杀" : "已取消收集");
    } else {
      collected.add(cur.id);
      toast((enemy ? "已击杀：" : "已记录：") + name);
    }
    persist();
    setCollectUI(collected.has(cur.id));
    scheduleRender();
    updateBloodMoonUI();
  });

  document.getElementById("detailClose").addEventListener("click", function () {
    detailEl.hidden = true;
    cur = null;
    scheduleRender();   // 关掉后该点回到常规规则，可以重新参与聚合
  });

  /* 位置缩略图：直接从本地瓦片裁切，无需额外图片资源 */
  var shotCache = {};
  var SHOT_Z = 6;            // 用第 6 层：视野够大，能看清「这是哪片区域」
  var SHOT_TS = 256;

  function drawShot(p, color) {
    var cv = document.getElementById("shotCanvas");
    var ctx = cv.getContext("2d");

    // 按容器实际尺寸 × 屏幕像素比渲染，避免拉伸和模糊
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var cw = cv.clientWidth || 346;
    var ch = cv.clientHeight || 152;
    if (cv.width !== Math.round(cw * dpr) || cv.height !== Math.round(ch * dpr)) {
      cv.width = Math.round(cw * dpr);
      cv.height = Math.round(ch * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    var W = cw, H = ch;

    var scale = Math.pow(2, SHOT_Z);
    var px = p.lng * scale;      // 该点在第 N 层的像素坐标
    var py = -p.lat * scale;
    var ts = SHOT_TS;

    var cx = Math.floor(px / ts), cy = Math.floor(py / ts);
    var need = [];
    for (var dx = -2; dx <= 2; dx++) {
      for (var dy = -2; dy <= 2; dy++) need.push([cx + dx, cy + dy]);
    }

    var raf = null;
    function paint() {
      if (raf) return;
      raf = requestAnimationFrame(function () {
        raf = null;
        ctx.fillStyle = "#05070a";
        ctx.fillRect(0, 0, W, H);

        need.forEach(function (t) {
          var img = shotCache[t[0] + "_" + t[1]];
          if (!img || !img.complete || !img.naturalWidth) return;
          ctx.drawImage(img, t[0] * ts - px + W / 2, t[1] * ts - py + H / 2, ts, ts);
        });

        // 中心微光，指向标记所在位置
        var g = ctx.createRadialGradient(W / 2, H / 2, 0, W / 2, H / 2, 72);
        g.addColorStop(0, hexA(color, 0.12));
        g.addColorStop(1, "rgba(0,0,0,0)");
        ctx.fillStyle = g;
        ctx.fillRect(0, 0, W, H);

        // 边缘压暗，收拢视线
        var v = ctx.createRadialGradient(W / 2, H / 2, W * 0.3, W / 2, H / 2, W * 0.68);
        v.addColorStop(0, "rgba(5,7,10,0)");
        v.addColorStop(1, "rgba(5,7,10,0.42)");
        ctx.fillStyle = v;
        ctx.fillRect(0, 0, W, H);
      });
    }

    need.forEach(function (t) {
      var key = t[0] + "_" + t[1];
      var cached = shotCache[key];
      if (cached) { if (cached.complete && cached.naturalWidth) paint(); return; }

      var img = new Image();
      img.onload = paint;
      img.onerror = function () {
        if (img.dataset.fb) return;         // 线上也失败就放弃这张
        img.dataset.fb = "1";
        img.src = TILE_ONLINE.replace("{z}", SHOT_Z).replace("{x}", t[0]).replace("{y}", t[1]);
      };
      img.src = TILE_LOCAL.replace("{z}", SHOT_Z).replace("{x}", t[0]).replace("{y}", t[1]);
      shotCache[key] = img;
    });

    paint();
    document.getElementById("shotTag").textContent = "位置预览 · 缩放 " + SHOT_Z + " 级";
  }

  function hexA(hex, a) {
    var h = hex.replace("#", "");
    if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
    var n = parseInt(h, 16);
    return "rgba(" + ((n >> 16) & 255) + "," + ((n >> 8) & 255) + "," + (n & 255) + "," + a + ")";
  }

  /* ----------------------------------------------------------
     6. 搜索
     ---------------------------------------------------------- */
  var qEl = document.getElementById("q");
  var resEl = document.getElementById("results");
  var searchIdx = buildSearchIndex();
  var activeRes = -1;

  function buildSearchIndex() {
    var idx = [];
    var seen = Object.create(null);
    MARKERS.forEach(function (m) {
      var key = m[1] + "|" + m[2] + "|" + m[3].toFixed(1) + "|" + m[4].toFixed(1);
      if (seen[key]) return;
      seen[key] = 1;
      idx.push({ cat: m[1], name: m[2], lat: m[4], lng: m[3], id: m[0], desc: m[5], flags: m[6] });
    });
    return idx;
  }

  function search(q) {
    q = q.trim().toLowerCase();
    if (!q) return [];
    var out = [];
    for (var i = 0; i < searchIdx.length; i++) {
      var it = searchIdx[i];
      var zh = (NAMES[it.name] || "").toLowerCase();
      var en = (ENS[it.name] || "").toLowerCase();
      var score = -1;
      if (zh === q || en === q) score = 100;
      else if (zh.indexOf(q) === 0 || en.indexOf(q) === 0) score = 80;
      else if (zh.indexOf(q) > -1 || en.indexOf(q) > -1) score = 50;
      if (score > 0) out.push({ it: it, s: score });
    }
    out.sort(function (a, b) { return b.s - a.s || a.it.name - b.it.name; });
    return out.slice(0, 40).map(function (x) { return x.it; });
  }

  function renderResults(list, q) {
    if (!list.length) {
      resEl.innerHTML = '<div class="res-empty">没有匹配「' + escapeHtml(q) + '」的标记</div>';
      resEl.hidden = false;
      return;
    }
    var html = list.map(function (it, i) {
      var c = CATS[it.cat];
      return '<div class="res-item" data-i="' + i + '">' +
        '<span class="ri-ico" style="--mk:' + c.color + '">' + iconSvg(c.icon) + "</span>" +
        '<span class="ri-zh">' + escapeHtml(NAMES[it.name] || ENS[it.name]) + "</span>" +
        '<span class="ri-en">' + escapeHtml(c.name) + "</span></div>";
    }).join("");
    resEl.innerHTML = html;
    resEl.hidden = false;
    resEl._list = list;
    activeRes = -1;
  }

  qEl.addEventListener("input", function () {
    var v = qEl.value;
    if (!v.trim()) { resEl.hidden = true; return; }
    renderResults(search(v), v);
  });

  qEl.addEventListener("keydown", function (e) {
    var items = resEl.querySelectorAll(".res-item");
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!items.length) return;
      activeRes = e.key === "ArrowDown"
        ? Math.min(items.length - 1, activeRes + 1)
        : Math.max(0, activeRes - 1);
      items.forEach(function (n, i) { n.classList.toggle("active", i === activeRes); });
      items[activeRes].scrollIntoView({ block: "nearest" });
    } else if (e.key === "Enter") {
      if (activeRes >= 0 && items[activeRes]) items[activeRes].click();
    } else if (e.key === "Escape") {
      resEl.hidden = true; qEl.blur();
    }
  });

  resEl.addEventListener("click", function (e) {
    var row = e.target.closest(".res-item");
    if (!row) return;
    var it = resEl._list[+row.dataset.i];
    resEl.hidden = true;
    qEl.value = NAMES[it.name] || ENS[it.name];
    qEl.blur();
    // 确保所属分类已开启
    var chain = [], c = it.cat;
    while (c !== null && c !== undefined) { chain.push(c); c = CATS[c].parent; }
    chain.forEach(function (i) { shown[i] = true; });
    syncCheckUI();
    ensurePointVisible(it);
    map.setView([it.lat, it.lng], 7, { animate: true });
    setTimeout(function () { openDetail(it); }, 260);
  });

  document.addEventListener("click", function (e) {
    if (!e.target.closest(".search-wrap")) resEl.hidden = true;
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "/" && document.activeElement !== qEl) {
      e.preventDefault(); qEl.focus();
    }
  });

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  /* ----------------------------------------------------------
     7. 进度 / 筛选 / 顶栏交互
     ---------------------------------------------------------- */
  var progressTotal = 0, progressDone = 0;

  function updateProgress() {
    var total = 0, done = 0;
    for (var i = 0; i < points.length; i++) {
      var p = points[i];
      /* 分母只算可打标点：地点 / 神庙 / 兴趣点不参与收集，算进来只会把进度条稀释掉。 */
      if (!COLLECTIBLE[p.cat]) continue;
      if (!catVisible(p.cat)) continue;
      total++;
      if (collected.has(p.id)) done++;
    }
    progressTotal = total;
    progressDone = done;
    document.getElementById("doneCount").textContent = done;
    document.getElementById("totalCount").textContent = total;
    document.getElementById("progressFill").style.width = total ? (done / total * 100) + "%" : "0";
    updateFilterBar();
  }

  /* ---------------- 标记过滤（三态） ---------------- */
  var filterSegEl = document.getElementById("filterSeg");

  function setCollectFilter(f) {
    if (f !== "only" && f !== "uncollected") f = "all";
    if (f === collectFilter) return;
    collectFilter = f;
    filterSegEl.querySelectorAll("button").forEach(function (b) {
      b.classList.toggle("on", b.dataset.f === f);
    });
    scheduleRender();
  }

  filterSegEl.addEventListener("click", function (e) {
    var b = e.target.closest("button[data-f]");
    if (b) setCollectFilter(b.dataset.f);
  });

  /**
   * 筛选状态条：开了筛选就得让人知道现在在筛什么、以及为什么地图是空的。
   * 三种收尾：池子为空 → 提示 + 「退出」；视野内为空 → 提示 + 「缩放到全部」；正常 → 数量 + 「退出」。
   */
  var filterBarEl = document.getElementById("filterBar");
  var filterBarText = document.getElementById("filterBarText");
  var filterBarAct = document.getElementById("filterBarAct");
  var filterBarAction = "exit";

  function updateFilterBar() {
    if (collectFilter === "all") { filterBarEl.hidden = true; return; }

    var isOnly = collectFilter === "only";
    var pool = isOnly ? progressDone : progressTotal - progressDone;
    var text, act, empty = false;

    if (pool <= 0) {
      text = isOnly ? "还没有标记" : "已经全部标记完成";
      act = "退出";
    } else if (visibleCount <= 0) {
      text = isOnly ? "当前视野没有已标记" : "当前视野没有未标记";
      act = "缩放到全部";
      empty = true;
    } else {
      text = (isOnly ? "仅显示已标记 · " : "仅显示未标记 · ") + pool;
      act = "退出";
    }

    if (filterBarText.textContent !== text) filterBarText.textContent = text;
    if (filterBarAct.textContent !== act) filterBarAct.textContent = act;
    filterBarEl.classList.toggle("empty", empty);
    filterBarAction = empty ? "fit" : "exit";
    filterBarEl.hidden = false;
  }

  filterBarAct.addEventListener("click", function () {
    if (filterBarAction === "fit") { map.fitBounds(bounds, { padding: [10, 10] }); return; }
    setCollectFilter("all");
  });

  /** 搜索命中一个被筛选挡掉的点时，先退回「全部」，否则定位过去也看不见 */
  function ensurePointVisible(p) {
    if (collectFilter === "all") return;
    var done = collected.has(p.id);
    if ((collectFilter === "only" && done) ||
        (collectFilter === "uncollected" && !done)) return;
    setCollectFilter("all");
    toast("已切回全部标记");
  }

  document.getElementById("allOn").addEventListener("click", function () {
    shown = shown.map(function () { return true; });
    syncCheckUI(); scheduleRender();
  });
  document.getElementById("allOff").addEventListener("click", function () {
    shown = shown.map(function () { return false; });
    syncCheckUI(); scheduleRender();
  });
  document.getElementById("btnFit").addEventListener("click", function () {
    map.fitBounds(bounds, { padding: [10, 10] });
  });

  document.getElementById("btnReset").addEventListener("click", function () {
    if (!collected.size) { toast("还没有收集记录"); return; }
    if (!confirm("确定清空全部 " + collected.size + " 条收集记录？此操作不可撤销。")) return;
    collected.clear(); persist(); scheduleRender(); updateBloodMoonUI(); toast("收集记录已清空");
  });

  /* 血月：只清敌人标记，装备 / 物品的收集记录不动。
     借游戏里血月让敌人复活的设定，反向用于「重置击杀记录」。 */
  if (btnBloodMoon) {
    btnBloodMoon.addEventListener("click", function () {
      var n = enemyMarkCount();
      if (!n) { toast("还没有敌人标记"); return; }
      if (!confirm("血月升起：将清除全部 " + n + " 条敌人标记，装备与物品的记录不受影响。此操作不可撤销。")) return;
      var drop = [];
      collected.forEach(function (id) { if (ENEMY_IDS.has(id)) drop.push(id); });
      drop.forEach(function (id) { collected.delete(id); });
      persist();
      // 详情卡若正开着且当前点是敌人，按钮要跟着变回未收集
      if (cur && ENEMY_IDS.has(cur.id)) setCollectUI(false);
      scheduleRender();
      updateBloodMoonUI();
      toast("血月已清除 " + drop.length + " 条敌人标记");
    });
  }

  /* 移动端抽屉 */
  var panelEl = document.getElementById("panel");
  document.getElementById("btnPanel").addEventListener("click", function (e) {
    e.stopPropagation();
    panelEl.classList.toggle("open");
  });
  map.on("click", function () { panelEl.classList.remove("open"); });

  /* ----------------------------------------------------------
     8. 启动
     ---------------------------------------------------------- */
  var toastTimer = null;
  function toast(msg) {
    var t = document.getElementById("toast");
    t.textContent = msg;
    t.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.classList.remove("show"); }, 1900);
  }

  buildTree();
  syncCheckUI();
  updateBloodMoonUI();
  scheduleRender();

  /* 支持带参打开：?z=7&x=112&y=-159&id=30345&q=神庙（可分享具体点位或检索词）
     x/y 的视口设置在上面那一帧的 rAF 里做（urlView），这里只处理检索词与点位详情。 */
  (function applyUrlParams() {
    var q = new URLSearchParams(location.search);
    var z = parseFloat(q.get("z"));
    var id = parseInt(q.get("id"), 10);
    var kw = q.get("q");

    if (kw) {
      qEl.value = kw;
      renderResults(search(kw), kw);
    }

    if (id) {
      var hit = points.filter(function (p) { return p.id === id; })[0];
      if (hit) {
        var chain = [], c = hit.cat;
        while (c !== null && c !== undefined) { chain.push(c); c = CATS[c].parent; }
        chain.forEach(function (i) { shown[i] = true; });
        syncCheckUI();
        ensurePointVisible(hit);
        map.setView([hit.lat, hit.lng], z || 7);
        setTimeout(function () { openDetail(hit); }, 320);
        return;
      }
    }
  })();

  window.__map = map;   // 便于调试
})();
