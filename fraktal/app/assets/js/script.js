// keep in sync with service.py
const MAX_ZOOM = 300;
const RESOLUTIONS = [];
for (let zoom = 0; zoom <= MAX_ZOOM; zoom++) {
  RESOLUTIONS.push(2**(-7 - zoom));
}
const MAX_RESOLUTION = RESOLUTIONS[0];

const EXTENT = [-14, -6, 14, 6];
const PROJECTION = new ol.proj.Projection({code:'0',units:'meters',extent:EXTENT,global:false,metersPerUnit:1,worldExtent:EXTENT});
PROJECTION.setExtent(EXTENT);
// const PROJECTION = null;

const TILE_SIZE = 256;
// move the origin if the center of the map is more pixels away, double precision can distinguish 2^53
const MAX_ORIGIN_DISTANCE = 2**30;
const INITIAL_ZOOM = 0;

// value of TileState.ERROR of OpenLayers, which is not part of the bundle
const TILE_STATE_ERROR = 3;

// part of the addresses, so browsers load tiles again if the images change, keep in sync with service.py
const IMAGE_VERSION = 3;

// time in milliseconds and movement in pixels
const LONG_PRESS_DELAY = 500;
const LONG_PRESS_TOLERANCE = 10;

// exact position (see position.js) of the point with the coordinates [0, 0] of OpenLayers
var originX = 0n;
var originY = 0n;
// exact position of the center of the map
var mapX = 0n;
var mapY = 0n;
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
  if (nominalCount < 1) {
    const exponent = 3 * Math.ceil(-Math.log10(nominalCount) / 3);
    suffix = ' &centerdot; 10<sup>-' + exponent + '</sup>';
    pointResolution *= 10 ** exponent;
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
  const constant = hasConstant ? `/${mapCX}/${mapCY}` : "";
  const address = `/wmts/${mapLayer}/${mapStyle}${constant}`;

  // for each zoom level: column and row of the tile which contains the origin. The numbers may be very large
  const firstTiles = RESOLUTIONS.map((_, zoom) => {
    const shift = BigInt(POSITION_BITS + 1 - zoom);
    return {column: originX >> shift, row: -originY >> shift, size: 1n << shift};
  });

  return new ol.source.TileImage({
    projection: PROJECTION,
    tileGrid: new ol.tilegrid.TileGrid({
      // upper left corner of these tiles
      origins: firstTiles.map(tile => [
        positionToNumber(tile.column * tile.size - originX),
        positionToNumber(-tile.row * tile.size - originY)
      ]),
      resolutions: RESOLUTIONS,
      tileSize: TILE_SIZE
    }),
    tileUrlFunction: ([zoom, x, y]) => {
      const column = firstTiles[zoom].column + BigInt(x);
      const row = firstTiles[zoom].row + BigInt(y);
      return `${address}/${zoom}/${column}/${row}.png?v=${IMAGE_VERSION}`;
    },
    attributions: '<a target="new" href="https://github.com/t0b3/fraktal">fraktal</a>',
    tileLoadFunction: loadTile
  });
}

// extent of the map relative to the origin
function getExtent() {
  const x = positionToNumber(originX);
  const y = positionToNumber(originY);
  return [EXTENT[0] - x, EXTENT[1] - y, EXTENT[2] - x, EXTENT[3] - y];
}

// create a view with the origin as center
function createView() {
  return new ol.View({
    center: [0, 0],
    zoom: mapZoom,
    projection: PROJECTION,
    maxResolution: MAX_RESOLUTION,
    extent: getExtent(),
    maxZoom: MAX_ZOOM,
    constrainResolution: true
  });
}

// convert coordinates of OpenLayers to an exact position
function getPosition(coordinate) {
  return [originX + numberToPosition(coordinate[0]), originY + numberToPosition(coordinate[1])];
}

// show only the first and the last digits of long numbers
function shorten(text) {
  return text.length > 24 ? text.slice(0, 12) + "…" + text.slice(-8) : text;
}

// use the center of the map as new origin
function moveOrigin() {
  originX = mapX;
  originY = mapY;
  updateSource();
  map.setView(createView());
  // otherwise OpenLayers converts pixels with the old origin until the next frame
  map.renderSync();
}

// move the origin if double precision is not exact enough any more
function checkOrigin() {
  const view = map.getView();
  // there is another check as soon as the map stands still
  if (view.getAnimating() || view.getInteracting()) {
    return;
  }
  const center = view.getCenter();
  if (Math.max(...center.map(Math.abs)) / view.getResolution() > MAX_ORIGIN_DISTANCE) {
    [mapX, mapY] = getPosition(center);
    moveOrigin();
  }
}

// TODO: read & build layers list and their params dynamically
function initializeMap() {
  originX = mapX;
  originY = mapY;

  wmtsLayer = new ol.layer.Tile({source: createSource()});

  const homeControl = new ol.control.ZoomToExtent({
    label: '',
  });
  // the extent is relative to the origin, so the one of the control does not fit
  homeControl.handleZoomToExtent = () => map.getView().fit(getExtent());

  map = new ol.Map({
    target: 'map',
    layers: [wmtsLayer],
    view: createView(),
    controls: ol.control
      .defaults.defaults({
        // rotate: false,
        attributionOptions: {
          collapsible: false
        }
      })
      .extend([
        homeControl
      ])
      .extend([
        new ol.control.MousePosition({
          coordinateFormat: coordinate => getPosition(coordinate)
            .map(position => shorten(formatPosition(position, Math.round(map.getView().getZoom())))).join(", "),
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
    // not within this event, because it is sent while OpenLayers draws a frame
    setTimeout(checkOrigin);
  });
}

// use a point of the map as constant for the Julia formulas
function setConstant(coordinate) {
  [mapCX, mapCY] = getPosition(coordinate).map(positionToNumber);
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
 * - x {BigInt} the exact position of the map center, as decimal number with any number of digits
 * - y {BigInt}
 * - zoom {Number} the zoom level of the map
 */
function readURL() {
  const searchParams = new URLSearchParams(location.search);

  mapX = 0n;
  mapY = 0n;
  mapZoom = INITIAL_ZOOM;
  mapCX = undefined;
  mapCY = undefined;
  mapLayer = "mandelbrot";
  mapStyle = "default";

  if (searchParams.has("x")) {
    mapX = clampPosition(parsePosition(searchParams.get("x")) ?? mapX, EXTENT[0], EXTENT[2]);
  }

  if (searchParams.has("y")) {
    mapY = clampPosition(parsePosition(searchParams.get("y")) ?? mapY, EXTENT[1], EXTENT[3]);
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
  map.getView().cancelAnimations();
  moveOrigin();
}

/**
 * Generate the URL search params for the current view and push it to the window history
 * @param {boolean} replace replace the current history entry instead of adding a new one
 */
function updateURL(replace = false) {
  const baseUrl = location.protocol + "//" + location.host + location.pathname;

  const searchParams = new URLSearchParams();

  [mapX, mapY] = getPosition(map.getView().getCenter());
  // whole levels are used, but OpenLayers calculates them with rounding errors like 51.00000000000001
  mapZoom = Math.round(map.getView().getZoom());

  searchParams.set("x", formatPosition(mapX, mapZoom));
  searchParams.set("y", formatPosition(mapY, mapZoom));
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

