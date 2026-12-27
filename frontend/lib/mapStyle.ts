import type { ExpressionSpecification, LayerSpecification, StyleSpecification, SymbolLayerSpecification } from '@maplibre/maplibre-gl-style-spec';
import { Colors } from '../constants/Colors';
import { HILLS_MAX_ZOOM } from './offline/area';

/** OpenFreeMap: free, no key. Needs the credit in MapCredit.tsx. */
export const TILES_SOURCE = 'tiles';
export const TILES_URL = 'https://tiles.openfreemap.org/planet';
/** Heights for the shading of hills. AWS Open Data: free, no key. Credit in MapCredit.tsx. */
const TERRAIN_SOURCE = 'terrain';
const TERRAIN_TILES = 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png';
export const TRAIL_SOURCE = 'trail';
/** The same data again. Phones hold back a whole source until its lettering has downloaded. */
export const NAMES_SOURCE = 'trail-names';

const FONT = ['Noto Sans Regular'];
const NAME: ExpressionSpecification = ['coalesce', ['get', 'name:latin'], ['get', 'name']];
const WATER = '#1B2B33';
const HALO = { 'text-halo-color': Colors.background, 'text-halo-width': 1.5 };

const tiles = { source: TILES_SOURCE } as const;

/** What covers the ground, in shades dim enough for the trail to stand out. */
const ground = (kind: string, color: string): LayerSpecification => (
  { id: kind, type: 'fill', ...tiles, 'source-layer': 'landcover', filter: ['==', ['get', 'class'], kind], paint: { 'fill-color': color } }
);

/**
 * Part of the app rather than downloaded, so the trail can be drawn without a connection.
 * Only the tiles and the lettering come from the network.
 */
export const mapStyle: StyleSpecification = {
  version: 8,
  sources: {
    [TILES_SOURCE]: { type: 'vector', url: TILES_URL },
    // Closer in than 13 the same tiles are stretched: hills don't need more, and it saves downloads
    [TERRAIN_SOURCE]: { type: 'raster-dem', tiles: [TERRAIN_TILES], encoding: 'terrarium', tileSize: 256, maxzoom: 13 },
  },
  glyphs: 'https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf',
  layers: [
    { id: 'background', type: 'background', paint: { 'background-color': Colors.surface } },
    ground('grass', '#1A2318'),
    ground('wood', '#1C2A1C'),
    ground('wetland', '#172620'),
    ground('rock', '#26261F'),
    ground('sand', '#2B271B'),
    ground('ice', '#323D42'),
    {
      id: 'hills',
      type: 'hillshade',
      source: TERRAIN_SOURCE,
      paint: { 'hillshade-exaggeration': 0.6, 'hillshade-shadow-color': '#000000', 'hillshade-highlight-color': '#4A574A', 'hillshade-accent-color': '#000000' },
    },
    { id: 'water', type: 'fill', ...tiles, 'source-layer': 'water', paint: { 'fill-color': WATER } },
    { id: 'waterway', type: 'line', ...tiles, 'source-layer': 'waterway', minzoom: 9, paint: { 'line-color': WATER, 'line-width': 1.5 } },
    {
      id: 'road',
      type: 'line',
      ...tiles,
      'source-layer': 'transportation',
      filter: ['match', ['get', 'class'], ['motorway', 'trunk', 'primary', 'secondary', 'tertiary', 'minor', 'service', 'track'], true, false],
      paint: { 'line-color': '#3A443A', 'line-width': ['interpolate', ['linear'], ['zoom'], 7, 0.6, 14, 3] },
    },
    {
      id: 'path',
      type: 'line',
      ...tiles,
      'source-layer': 'transportation',
      minzoom: 11,
      filter: ['==', ['get', 'class'], 'path'],
      paint: { 'line-color': '#566256', 'line-width': 1, 'line-dasharray': [3, 2] },
    },
    {
      id: 'water-name',
      type: 'symbol',
      ...tiles,
      'source-layer': 'water_name',
      minzoom: 10,
      filter: ['==', ['geometry-type'], 'Point'],
      layout: { 'text-field': NAME, 'text-font': FONT, 'text-size': 11, 'text-max-width': 7 },
      paint: { 'text-color': '#6F8F9E', ...HALO },
    },
    {
      id: 'peak',
      type: 'symbol',
      ...tiles,
      'source-layer': 'mountain_peak',
      minzoom: 10,
      // Its height below the name, where that is known
      layout: {
        'text-field': ['case', ['has', 'ele_ft'], ['concat', NAME, '\n', ['to-string', ['get', 'ele_ft']], ' ft'], NAME],
        'text-font': FONT,
        'text-size': 11,
        'text-max-width': 7,
      },
      paint: { 'text-color': '#8D9A8D', ...HALO },
    },
    {
      id: 'town',
      type: 'symbol',
      ...tiles,
      'source-layer': 'place',
      filter: ['match', ['get', 'class'], ['city', 'town', 'village'], true, false],
      layout: { 'text-field': NAME, 'text-font': FONT, 'text-size': 12 },
      paint: { 'text-color': '#8D9A8D', ...HALO },
    },
  ],
};

/**
 * The same map, held to one day's tiles. A saved trail's map is only found under the
 * address it was saved from, and that changes every week.
 */
export function offlineStyle(tiles: string): StyleSpecification {
  return {
    ...mapStyle,
    sources: {
      [TILES_SOURCE]: { type: 'vector', tiles: [tiles], maxzoom: 14 },
      // Coarser than online, to keep the download small
      [TERRAIN_SOURCE]: { type: 'raster-dem', tiles: [TERRAIN_TILES], encoding: 'terrarium', tileSize: 256, maxzoom: HILLS_MAX_ZOOM },
    },
  };
}

const hasRole = (role: string): ExpressionSpecification => ['==', ['get', 'role'], role];
const round = { 'line-cap': 'round', 'line-join': 'round' } as const;
const trail = { source: TRAIL_SOURCE } as const;

/** Thinner from zoom 15 in, so that a line that doubles back can still be followed. */
const thinning = (from: number, to: number): ExpressionSpecification => ['interpolate', ['linear'], ['zoom'], 15, from, 19, to];

/** The trail and what's chosen on it, bottom to top. See trailFeatures. */
export const trailLayers: Exclude<LayerSpecification, { type: 'background' }>[] = [
  { id: 'trail-line', type: 'line', ...trail, filter: hasRole('trail'), layout: round, paint: { 'line-color': Colors.textSecondary, 'line-width': thinning(2.5, 1) } },
  { id: 'trail-part', type: 'line', ...trail, filter: hasRole('part'), layout: round, paint: { 'line-color': Colors.primary, 'line-width': thinning(6, 1.5) } },
  { id: 'trail-route', type: 'line', ...trail, filter: hasRole('route'), layout: round, paint: { 'line-color': ['get', 'color'], 'line-width': thinning(5, 1.5) } },
  {
    id: 'trail-places',
    type: 'circle',
    ...trail,
    filter: hasRole('place'),
    paint: {
      'circle-color': Colors.background,
      'circle-stroke-color': Colors.accent,
      // Small while they crowd each other
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 7, 1, 12, 4],
      'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 7, 0.75, 12, 2],
    },
  },
  { id: 'trail-start', type: 'circle', ...trail, filter: hasRole('start'), paint: { 'circle-color': Colors.background, 'circle-radius': thinning(7, 4), 'circle-stroke-color': Colors.primary, 'circle-stroke-width': thinning(4, 2) } },
  { id: 'trail-route-start', type: 'circle', ...trail, filter: hasRole('route-start'), paint: { 'circle-color': Colors.background, 'circle-radius': 7, 'circle-stroke-color': ['get', 'color'], 'circle-stroke-width': 4 } },
  { id: 'trail-end', type: 'circle', ...trail, filter: hasRole('end'), paint: { 'circle-color': Colors.primary, 'circle-radius': thinning(8, 5), 'circle-stroke-color': Colors.text, 'circle-stroke-width': thinning(2.5, 1.5) } },
  // Where a photo was taken
  { id: 'trail-photos', type: 'circle', ...trail, filter: hasRole('photo'), paint: { 'circle-color': Colors.accent, 'circle-radius': 8, 'circle-stroke-color': Colors.text, 'circle-stroke-width': 3 } },
  // The point being looked at on the elevation chart
  { id: 'trail-spot', type: 'circle', ...trail, filter: hasRole('spot'), paint: { 'circle-color': '#4AA8E0', 'circle-radius': 8, 'circle-stroke-color': Colors.text, 'circle-stroke-width': 3 } },
];

/** Missing without a connection, which must not hide the rest. */
export const nameLayer: SymbolLayerSpecification = {
  id: 'trail-place-names',
  type: 'symbol',
  source: NAMES_SOURCE,
  filter: hasRole('place'),
  layout: {
    'text-field': ['get', 'name'],
    'text-font': FONT,
    'text-size': 12,
    'text-max-width': 8,
    // Beside the trail rather than on it, where there is room
    'text-variable-anchor': ['left', 'right', 'top', 'bottom'],
    'text-radial-offset': 0.8,
    'text-justify': 'auto',
    'symbol-sort-key': ['get', 'rank'],
  },
  paint: { 'text-color': Colors.text, ...HALO },
};
