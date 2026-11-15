/* ============================================================
   《塞尔达旷野之息》互动地图
   纯前端、零联网依赖（瓦片本地优先，缺失时回退源站）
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
  var TILE_ONLINE = "https://zeldamaps.com/tiles/" + META.tileURL + "/{z}_{x}_{y}." + META.tileExt;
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
     1. 收集状态
     ---------------------------------------------------------- */
  var collected = new Set();
  try {
    var saved = JSON.parse(localStorage.getItem(STORE_KEY) || "[]");
    if (Array.isArray(saved)) saved.forEach(function (id) { collected.add(id); });
  } catch (e) { /* 忽略损坏的存储 */ }

  function persist() {
    try { localStorage.setItem(STORE_KEY, JSON.stringify(Array.from(collected))); } catch (e) {}
  }

  /* ----------------------------------------------------------
     1b. 血月：一键清除全部敌人标记
     借游戏里「血月让敌人复活」的设定，反向用于清空击杀记录。
     只清敌人子树（ENEMY_IDS），装备 / 物品 / 神庙等记录一律不动。
     根按名字查，不写死下标；后代用上面算好的 catDescendants。
     ---------------------------------------------------------- */
  var ENEMY_ROOT = -1;
  CATS.forEach(function (c, i) {
    if ((c.parent === null || c.parent === undefined) && c.name === "敌人") ENEMY_ROOT = i;
  });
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

  /* 本地瓦片优先，缺失自动回退到源站 */
  var Tiles = L.TileLayer.extend({
    createTile: function (coords, done) {
      var tile = document.createElement("img");
      tile.alt = "";
      tile.setAttribute("role", "presentation");

      var local = L.Util.template(TILE_LOCAL, { z: coords.z, x: coords.x, y: coords.y });
      var online = L.Util.template(TILE_ONLINE, { z: coords.z, x: coords.x, y: coords.y });

      tile.onload = function () { done(null, tile); };
      tile.onerror = function () {
        if (tile.dataset.fb) { done(new Error("tile missing"), tile); return; }
        tile.dataset.fb = "1";
        tile.src = online;   // 本地还没下到这一张，先用线上顶
      };
      tile.src = local;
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
       （默认）borders=game —— 游戏本体 MapTower 的 15 个塔域多边形（data/regions-game.js）
       ?borders=fine       —— 从参照图白线逐像素矢量化得到的细分界线（data/regions.js）
     默认给数据版：它由游戏坐标直接算出，没有描线带来的抖动与断口，也能逐点复核。 */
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
     不是按字数或面积拍的；objmap 的 622 个锚点里 1/2/4/8 各 8/24/483/107 条。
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
