/**
 * Exact positions for deep zoom levels.
 *
 * OpenLayers calculates in double precision, which has about 16 digits. This is not enough to
 * distinguish the pixels from zoom level 45 on. So positions are stored as BigInt, which are
 * multiples of 2^-POSITION_BITS, and OpenLayers only gets the small distance to an origin nearby.
 */
const POSITION_BITS = 512;
const POSITION_ONE = 1n << BigInt(POSITION_BITS);

// convert a number exactly
function numberToPosition(number) {
  if (number === 0) {
    return 0n;
  }
  // number = mantissa * 2^exponent, the mantissa is an integer
  const exponent = Math.floor(Math.log2(Math.abs(number))) - 53;
  const mantissa = BigInt(Math.round(number / 2 ** exponent));
  const shift = BigInt(POSITION_BITS + exponent);
  return shift >= 0n ? mantissa << shift : mantissa >> -shift;
}

// convert to the nearest number, small values keep all of their digits
function positionToNumber(position) {
  return Number(position) / 2 ** POSITION_BITS;
}

// read a decimal number with any number of digits, like -0.123 or 1e-7. Return undefined if it is invalid
function parsePosition(text) {
  const match = /^\s*([+-]?)(\d*)\.?(\d*)(?:e([+-]?\d{1,3}))?\s*$/i.exec(text);
  if (!match || !(match[2] + match[3])) {
    return undefined;
  }
  const exponent = Number(match[4] || 0) - match[3].length;
  let position = BigInt(match[2] + match[3]) * POSITION_ONE;
  if (exponent >= 0) {
    position *= 10n ** BigInt(exponent);
  } else {
    const divisor = 10n ** BigInt(-exponent);
    position = (position + divisor / 2n) / divisor;
  }
  return match[1] === "-" ? -position : position;
}

function clampPosition(position, min, max) {
  const [low, high] = [numberToPosition(min), numberToPosition(max)];
  return position < low ? low : position > high ? high : position;
}

// write as decimal number with as many digits as needed for a zoom level, that is 1/100 pixel
function formatPosition(position, zoom) {
  const digits = Math.ceil((zoom + 7) * Math.log10(2)) + 2;
  const absolute = position < 0n ? -position : position;
  const rounded = (absolute * 10n ** BigInt(digits) + POSITION_ONE / 2n) / POSITION_ONE;
  const text = rounded.toString().padStart(digits + 1, "0");
  const fraction = text.slice(-digits).replace(/0+$/, "");
  return (position < 0n && rounded > 0n ? "-" : "") + text.slice(0, -digits) + (fraction && "." + fraction);
}
