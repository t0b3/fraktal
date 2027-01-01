// OpenLayers can not store the position of deeper zoom levels, keep in sync with service.py
const MAX_ZOOM = 45;
const RESOLUTIONS = [];
for (let zoom = 0; zoom <= MAX_ZOOM; zoom++) {
  RESOLUTIONS.push(2**(-7 - zoom));
}
const MAX_RESOLUTION = RESOLUTIONS[0];

const EXTENT = [-14, -6, 14, 6];
const PROJECTION = new ol.proj.Projection({code:'0',units:'meters',extent:EXTENT,global:false,metersPerUnit:1,worldExtent:EXTENT});
PROJECTION.setExtent(EXTENT);
// const PROJECTION = null;

const CENTER_X = 0;
const CENTER_Y = 0;
const INITIAL_ZOOM = 0;

// value of TileState.ERROR of OpenLayers, which is not part of the bundle
const TILE_STATE_ERROR = 3;

// part of the addresses, so browsers load tiles again if the images change, keep in sync with service.py
const IMAGE_VERSION = 3;

// time in milliseconds and movement in pixels
const LONG_PRESS_DELAY = 500;
const LONG_PRESS_TOLERANCE = 10;

var mapX = CENTER_X;
var mapY = CENTER_Y;
var mapZoom = INITIAL_ZOOM;
var mapLayer = "mandelbrot";
var mapStyle = "default";
var mapCX, mapCY;

var map;
var wmtsLayer;

var qrcode = new QRCode("qrcode");

function initialize() {
    readURL();
    initializeMap();
    markActiveRows();
    // complete the address without a new history entry
    updateURL(true);
    window.addEventListener("popstate", restoreURL);

    const modal = document.getElementById("modal");
    document.getElementById("share-mailto").addEventListener("click", ()=>{open("mailto:?subject=Fraktal&body="+encodeURIComponent(location.href))});
    document.getElementById("share-qr").addEventListener("click", ()=>{qrcode.makeCode(location.href); modal.classList.toggle("hidden");});
    document.getElementById("modal").addEventListener("click", ()=>{qrcode.makeCode(location.href); modal.classList.toggle("hidden");});
    if ('ontouchstart' in window) {
        document.getElementById("ol-touch").classList.toggle("ol-touch")
    }
}


// override ol.control.ScaleLine class with custom updateElement method
ol.control.ScaleLine.prototype.updateElement_ = function () {
  const DEFAULT_DPI = 25.4 / 0.28;
  const LEADING_DIGITS = [1, 2, 5];

  const viewState = this.viewState_;

  if (!viewState) {
    if (this.renderedVisible_) {
      this.element.style.display = 'none';
      this.renderedVisible_ = false;
    }
    return;
  }

  let pointResolution = ol.proj.getPointResolution(
    viewState.projection,
    viewState.resolution,
    viewState.center,
    'm',
  );

  const minWidth =
    (this.minWidth_ * (this.dpi_ || DEFAULT_DPI)) / DEFAULT_DPI;

  const maxWidth =
    this.maxWidth_ !== undefined
      ? (this.maxWidth_ * (this.dpi_ || DEFAULT_DPI)) / DEFAULT_DPI
      : undefined;

  let nominalCount = minWidth * pointResolution;
  nominalCount *= 1.1; // compensate rounding issue;
  let suffix;
  if (nominalCount < 1e-12) {
    suffix = ' &centerdot; 10<sup>-15</sup>';
    pointResolution *= 1e15;
  } else if (nominalCount < 1e-9) {
    suffix = ' &centerdot; 10<sup>-12</sup>';
    pointResolution *= 1e12;
  } else if (nominalCount < 1e-6) {
    suffix = ' &centerdot; 10<sup>-9</sup>';
    pointResolution *= 1e9;
  } else if (nominalCount < 0.001) {
    suffix = ' &centerdot; 10<sup>-6</sup>';
    pointResolution *= 1000000;
  } else if (nominalCount < 1) {
    suffix = ' &centerdot; 10<sup>-3</sup>';
    pointResolution *= 1000;
  } else if (nominalCount < 1000) {
    suffix = '';
  } else {
    suffix = ' &centerdot; 10<sup>3</sup>';
    pointResolution /= 1000;
  }

  let i = 3 * Math.floor(Math.log(minWidth * pointResolution) / Math.log(10));
  let count, width, decimalCount;
  let previousCount, previousWidth, previousDecimalCount;
  while (true) {
    decimalCount = Math.floor(i / 3);
    const decimal = Math.pow(10, decimalCount);
    count = LEADING_DIGITS[((i % 3) + 3) % 3] * decimal;
    width = Math.round(count / pointResolution);
    if (isNaN(width)) {
      this.element.style.display = 'none';
      this.renderedVisible_ = false;
      return;
    }
    if (maxWidth !== undefined && width >= maxWidth) {
      count = previousCount;
      width = previousWidth;
      decimalCount = previousDecimalCount;
      break;
    } else if (width >= minWidth) {
      break;
    }
    previousCount = count;
    previousWidth = width;
    previousDecimalCount = decimalCount;
    ++i;
  }
  const html = this.scaleBar_
    ? this.createScaleBar(width, count, suffix)
    : count.toFixed(decimalCount < 0 ? -decimalCount : 0) + ' ' + suffix;

  if (this.renderedHTML_ != html) {
    this.innerElement_.innerHTML = html;
    this.renderedHTML_ = html;
  }

  if (this.renderedWidth_ != width) {
    this.innerElement_.style.width = width + 'px';
    this.renderedWidth_ = width;
  }

  if (!this.renderedVisible_) {
    this.element.style.display = '';
    this.renderedVisible_ = true;
  }
}


// formulas which use the constant cx/cy
const FORMULAS_WITH_CONSTANT = ["julia", "julia4"];

// tiles which are loading, with the controllers to abort them
const loadingTiles = new Map();
// tiles which were aborted and need to be loaded if they become visible again
const abortedTiles = new Set();

// load a tile by fetch, because OpenLayers does not abort images
function loadTile(tile, url) {
  const controller = new AbortController();
  loadingTiles.set(tile, controller);

  fetch(url, {signal: controller.signal})
    .then(response => {
      if (!response.ok) {
        throw new Error(response.statusText);
      }
      return response.blob();
    })
    .then(blob => {
      const image = tile.getImage();
      const imageURL = URL.createObjectURL(blob);
      const revoke = () => URL.revokeObjectURL(imageURL);
      image.addEventListener("load", revoke, {once: true});
      image.addEventListener("error", revoke, {once: true});
      image.src = imageURL;
    })
    .catch(() => {
      // tiles of an old source are not needed again
      if (controller.signal.aborted && loadingTiles.has(tile)) {
        abortedTiles.add(tile);
      }
      tile.setState(TILE_STATE_ERROR);
    })
    .finally(() => loadingTiles.delete(tile));
}

// abort all tiles which are not visible any more, so the server stops calculating them
function abortHiddenTiles() {
  const view = map.getView();
  const tileGrid = wmtsLayer.getSource().getTileGrid();
  const zoom = tileGrid.getZForResolution(view.getResolution());
  const extent = view.calculateExtent(map.getSize());
  const isVisible = tile => tile.getTileCoord()[0] === zoom &&
    ol.extent.intersects(tileGrid.getTileCoordExtent(tile.getTileCoord()), extent);

  loadingTiles.forEach((controller, tile) => {
    if (!isVisible(tile)) {
      controller.abort();
    }
  });
  abortedTiles.forEach(tile => {
    if (isVisible(tile)) {
      abortedTiles.delete(tile);
      // OpenLayers may have dropped the tile in the meantime
      if (tile.getState() === TILE_STATE_ERROR) {
        tile.load();
      }
    }
  });
}

// load all tiles again with the current formula, style and constant
function updateSource() {
  loadingTiles.forEach(controller => controller.abort());
  loadingTiles.clear();
  abortedTiles.clear();
  wmtsLayer.setSource(createSource());
}

// create the tile source for the current formula, style and constant
function createSource() {
  // the address contains the constant only if needed, so all other tiles stay in the browser cache
  const hasConstant = FORMULAS_WITH_CONSTANT.includes(mapLayer) && mapCX !== undefined && mapCY !== undefined;
  const constant = hasConstant ? "/{CX}/{CY}" : "";

  return new ol.source.WMTS({
    url: "/wmts/{Formula}/{Palette}" + constant + "/{TileMatrix}/{TileCol}/{TileRow}.png?v=" + IMAGE_VERSION,
    tileGrid: new ol.tilegrid.WMTS({
      origin: [CENTER_X,CENTER_Y],
      resolutions: RESOLUTIONS,
      matrixIds: RESOLUTIONS.map((_, i) => i)
    }),
    layer: mapLayer,
    style: mapStyle,
    // OpenLayers caches tiles by dimensions only, so they need to contain everything that changes the image
    dimensions: {
      'Formula': mapLayer,
      'Palette': mapStyle,
      ...(hasConstant && {'CX': mapCX, 'CY': mapCY})
    },
    format: 'image/png',
    attributions: '<a target="new" href="https://github.com/t0b3/fraktal">fraktal</a>',
    requestEncoding: "REST",
    tileLoadFunction: loadTile
  });
}

// TODO: read & build layers list and their params dynamically
function initializeMap() {

  wmtsLayer = new ol.layer.Tile({source: createSource()});

  map = new ol.Map({
    target: 'map',
    layers: [wmtsLayer],
    view: new ol.View({
      center: [mapX, mapY],
      zoom: mapZoom,
      projection: PROJECTION,
      maxResolution: MAX_RESOLUTION,
      extent: EXTENT,
      maxZoom: MAX_ZOOM,
      constrainResolution: true
    }),
    controls: ol.control
      .defaults.defaults({
        // rotate: false,
        attributionOptions: {
          collapsible: false
        }
      })
      .extend([
        new ol.control.ZoomToExtent({
          label: '',
          // extent: EXTENT
        })
      ])
      .extend([
        new ol.control.MousePosition({
          coordinateFormat: ol.coordinate.createStringXY(16),
          // projection: PROJECTION,
          className: 'custom-mouse-position',
          target: document.getElementById('mouse-position'),
          undefinedHTML: '&nbsp;'
        })
      ])
      .extend([
        new ol.control.ScaleLine({
          target: document.getElementById("scale-line"),
          // units: "metric",
          minWidth: 256
        })
      ]),
    interactions: ol.interaction
      .defaults.defaults({
        altShiftDragRotate:false,
        pinchRotate:false
      }),
    // logo: false
  });

/*
  map.on('pointermove', function(event) {
    //console.log(event.coordinate);
  });
*/

  // right click, some mobile browsers also send this event on a long press
  map.on('contextmenu', function(event) {
    event.preventDefault();
    setConstant(event.coordinate);
  });
  addLongPressListener(map.getViewport(), function(event) {
    setConstant(map.getEventCoordinate(event));
  });

/*
  wmtsLayer.on("prerender", function(event) {
      event.context.imageSmoothingEnabled = false;
      event.context.webkitImageSmoothingEnabled = false;
      event.context.mozImageSmoothingEnabled = false;
      event.context.msImageSmoothingEnabled = false;
  });
*/

  map.on("moveend", function(event) {
    abortHiddenTiles();
    updateURL();
  });
}

// use a point of the map as constant for the Julia formulas
function setConstant(coordinate) {
  [mapCX, mapCY] = coordinate;
  if (FORMULAS_WITH_CONSTANT.includes(mapLayer)) {
    updateSource();
  }
  updateURL();
}

// call the listener if one finger rests on the element, but not if it moves or if there are more fingers
function addLongPressListener(element, listener) {
  const fingers = new Set();
  let timer, start;
  const cancel = () => clearTimeout(timer);
  const release = event => {
    fingers.delete(event.pointerId);
    cancel();
  };

  element.addEventListener("pointerdown", event => {
    if (event.pointerType !== "touch") {
      return;
    }
    fingers.add(event.pointerId);
    cancel();
    if (fingers.size === 1) {
      start = event;
      timer = setTimeout(() => listener(start), LONG_PRESS_DELAY);
    }
  });
  // the finger may leave the element, so listen on the whole document
  document.addEventListener("pointermove", event => {
    if (fingers.has(event.pointerId) &&
        Math.hypot(event.clientX - start.clientX, event.clientY - start.clientY) > LONG_PRESS_TOLERANCE) {
      cancel();
    }
  }, true);
  document.addEventListener("pointerup", release, true);
  document.addEventListener("pointercancel", release, true);
}

// highlight the current formula and style
function markActiveRows() {
  document.querySelectorAll("[data-formula]").forEach(row => {
    row.classList.toggle("active", row.dataset.formula === mapLayer);
  });
  document.querySelectorAll("[data-style]").forEach(row => {
    row.classList.toggle("active", row.dataset.style === mapStyle);
  });
}

function handleLayerRowClicked(event, layerId) {
  mapLayer = layerId;
  markActiveRows();
  updateSource();
  updateURL();
}

function handleStyleRowClicked(event, styleId) {
  mapStyle = styleId;
  markActiveRows();
  updateSource();
  updateURL();
}


function handleLayersTitleClick() {
  const layersBody = document.getElementById("layers-body");
  const caret = document.getElementById("layers-caret");

  layersBody.classList.toggle("hidden");
  caret.classList.toggle("caret-up");
  caret.classList.toggle("caret-down");
}


function handleStylesTitleClick() {
  const stylesBody = document.getElementById("styles-body");
  const caret = document.getElementById("styles-caret");

  stylesBody.classList.toggle("hidden");
  caret.classList.toggle("caret-up");
  caret.classList.toggle("caret-down");
}



/**
 * Read the URL search params and set the variables according to them.
 * This makes it possible to share the link to a specific view.
 * Possible params:
 * - mapX {Number} the X Coordinate of the map center
 * - mapY {Number} the YCoordinate of the map center
 * - zoom {Number} the zoom level of the map
 */
function readURL() {
  const searchParams = new URLSearchParams(location.search);

  mapX = CENTER_X;
  mapY = CENTER_Y;
  mapZoom = INITIAL_ZOOM;
  mapCX = undefined;
  mapCY = undefined;
  mapLayer = "mandelbrot";
  mapStyle = "default";

  if (searchParams.has("x")) {
    const x = parseFloat(searchParams.get("x"));
    if (!Number.isNaN(x)) {
      mapX = x;
    }
  }

  if (searchParams.has("y")) {
    const y = parseFloat(searchParams.get("y"));
    if (!Number.isNaN(y)) {
      mapY = y;
    }
  }

  if (searchParams.has("zoom")) {
    const zoom = parseFloat(searchParams.get("zoom"));
    if (!Number.isNaN(zoom)) {
      mapZoom = zoom;
    }
  }

  if (searchParams.has("cx")) {
    const cx = parseFloat(searchParams.get("cx"));
    if (!Number.isNaN(cx)) {
      mapCX = cx;
    }
  }

  if (searchParams.has("cy")) {
    const cy = parseFloat(searchParams.get("cy"));
    if (!Number.isNaN(cy)) {
      mapCY = cy;
    }
  }

  if (searchParams.has("formula")) {
    const formula = searchParams.get("formula").toLowerCase();
    if (document.querySelector(`[data-formula="${CSS.escape(formula)}"]`)) {
      mapLayer = formula;
    }
  }

  if (searchParams.has("style")) {
    const style = searchParams.get("style").toLowerCase();
    if (document.querySelector(`[data-style="${CSS.escape(style)}"]`)) {
      mapStyle = style;
    }
  }
}

/**
 * Show the view of the current URL, i.e. after the back or forward button was used
 */
function restoreURL() {
  readURL();
  markActiveRows();
  updateSource();

  const view = map.getView();
  view.cancelAnimations();
  // setting the zoom may move the center, so keep the values of the URL
  const center = [mapX, mapY];
  view.setZoom(mapZoom);
  view.setCenter(center);
}

/**
 * Generate the URL search params for the current view and push it to the window history
 * @param {boolean} replace replace the current history entry instead of adding a new one
 */
function updateURL(replace = false) {
  const baseUrl = location.protocol + "//" + location.host + location.pathname;

  const searchParams = new URLSearchParams();

  mapX = map.getView().getCenter()[0];
  mapY = map.getView().getCenter()[1];
  mapZoom = map.getView().getZoom();

  searchParams.set("x", mapX);
  searchParams.set("y", mapY);
  if (mapZoom != undefined) {
    searchParams.set("zoom", mapZoom);
  }
  if (mapCX != undefined) {
    searchParams.set("cx", mapCX);
  }
  if (mapCY != undefined) {
    searchParams.set("cy", mapCY);
  }
  searchParams.set("formula", mapLayer);
  searchParams.set("style", mapStyle);

  const url = baseUrl + "?" + searchParams.toString();

  // nothing changed, i.e. the view was restored from the history
  if (url === location.href) {
    return;
  }
  if (replace) {
    window.history.replaceState({}, "", url);
  } else {
    window.history.pushState({}, "", url);
  }
}

initialize();

