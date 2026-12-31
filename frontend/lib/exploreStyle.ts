import type { CircleLayerSpecification, FilterSpecification, LayerSpecification, LineLayerSpecification, RasterLayerSpecification, SourceSpecification, StyleSpecification } from '@maplibre/maplibre-gl-style-spec';
import { Colors } from '../constants/Colors';
import { apiAddress } from './api';
import { BASE_PHOTOS, IMPORTS_COLOR, type MapChoice, PHOTO_MAX_ZOOM } from './mapChoice';
import { mapStyle, TILES_SOURCE } from './mapStyle';
import type { Bounds, LngLat } from './trailMap';

/** What the Explore map draws, for browsers and phones alike. */

/** A trail that was picked on the map. */
export interface MapTrail {
  id: number;
  name: string;
}

/** A search result, shown where it starts. */
export interface MapPin extends MapTrail {
  at: LngLat;
}

export interface ExploreMapHandle {
  /** `underCard` keeps it clear of the card in the map's top corner. */
  show: (bounds: Bounds, underCard?: boolean) => void;
}

export interface ExploreMapProps {
  ref: React.Ref<ExploreMapHandle>;
  bounds: Bounds;
  choice: MapChoice;
  /** The boxes of areas that were imported, outlined while `choice` shows them. */
  imports: Bounds[];
  pins: MapPin[];
  /** The trail to stand out. */
  marked: number | null;
  onMove: (bounds: Bounds, zoom: number) => void;
  /** The trails that were tapped: none, one, or several that share a path. */
  onPick: (trails: MapTrail[]) => void;
  onFail: () => void;
}

const ALL_TRAILS = 'all-trails';
export const LINES = 'explore-lines';
export const DOTS = 'explore-dots';
export const MARKED = 'explore-marked';
export const PARKS = 'explore-parks';
export const IMPORTS = 'explore-imports';
export const IMPORTS_FILL = 'explore-imports-fill';
export const PINS = 'explore-pins';
/** Dots up to here and lines from here. The server's tiles have lines from this zoom too. */
export const LINES_FROM = 7;
/** A few states across a phone. Further out nothing is asked of the server. */
export const TRAILS_FROM = 4.5;
/** Without it phones fetch those of the whole world too, to have something to show at once. */
const TILES_FROM = Math.floor(TRAILS_FROM);
const TILES_TO = 14;
/** What a tap on a dot zooms in by. */
export const DOT_ZOOM = 2;
export const MAX_ZOOM_TO_PLACE = 13;
export const PADDING = 32;
export const CARD_ROOM = 104;
/** Pale, so that it stands out from the greens of the ground and from a photo. */
const TRAIL_COLOR = Colors.accent;
const MARKED_COLOR = '#D4E157';
const PARK_OPACITY = 0.14;

const trails = { source: ALL_TRAILS, 'source-layer': 'trails' } as const;
const round = { 'line-cap': 'round', 'line-join': 'round' } as const;
export const isMarked = (id: number | null): FilterSpecification => ['==', ['id'], id ?? -1];
/** The printed map is pale, so there trails are dark. */
export const trailColor = ({ base }: MapChoice) => (base === 'topo' ? Colors.background : TRAIL_COLOR);

/** Parks under the trails, so that one without any stands out. */
const park: LayerSpecification = {
  id: PARKS,
  type: 'fill',
  source: TILES_SOURCE,
  'source-layer': 'park',
  paint: { 'fill-color': Colors.primary, 'fill-opacity': PARK_OPACITY },
};
const importLayers: LayerSpecification[] = [
  { id: IMPORTS_FILL, type: 'fill', source: IMPORTS, layout: { visibility: 'none' }, paint: { 'fill-color': IMPORTS_COLOR, 'fill-opacity': 0.07 } },
  { id: IMPORTS, type: 'line', source: IMPORTS, layout: { visibility: 'none' }, paint: { 'line-color': IMPORTS_COLOR, 'line-width': 1.5 } },
];
const trailLines: LayerSpecification = { id: LINES, type: 'line', ...trails, minzoom: LINES_FROM, layout: round, paint: { 'line-color': TRAIL_COLOR, 'line-width': ['interpolate', ['linear'], ['zoom'], 7, 0.6, 8, 0.8, 12, 2, 16, 3.5] } };
const trailDots: LayerSpecification = {
  id: DOTS,
  type: 'circle',
  source: ALL_TRAILS,
  'source-layer': 'starts',
  minzoom: TRAILS_FROM,
  maxzoom: LINES_FROM,
  paint: { 'circle-color': TRAIL_COLOR, 'circle-opacity': 0.75, 'circle-radius': ['interpolate', ['linear'], ['get', 'trails'], 1, 1.5, 20, 4] },
};
export const markedLine: LineLayerSpecification = { id: MARKED, type: 'line', ...trails, minzoom: LINES_FROM, filter: isMarked(null), layout: round, paint: { 'line-color': MARKED_COLOR, 'line-width': ['interpolate', ['linear'], ['zoom'], 8, 3, 16, 7] } };
export const pinLayer: CircleLayerSpecification = {
  id: PINS,
  type: 'circle',
  source: PINS,
  paint: {
    'circle-color': ['case', ['get', 'isMarked'], MARKED_COLOR, Colors.primary],
    'circle-radius': ['case', ['get', 'isMarked'], 9, 6],
    'circle-stroke-color': Colors.background,
    'circle-stroke-width': 2,
  },
};

const none: GeoJSON.FeatureCollection = { type: 'FeatureCollection', features: [] };

export const pinFeatures = (pins: MapPin[], marked: number | null): GeoJSON.FeatureCollection => ({
  type: 'FeatureCollection',
  // The marked one last, to lie over the others
  features: [...pins]
    .sort((a, b) => Number(a.id === marked) - Number(b.id === marked))
    .map(({ id, name, at }) => ({ type: 'Feature', properties: { id, name, isMarked: id === marked }, geometry: { type: 'Point', coordinates: at } })),
});

export const outlines = (boxes: Bounds[]): GeoJSON.Feature => ({
  type: 'Feature',
  properties: {},
  geometry: { type: 'MultiPolygon', coordinates: boxes.map(([west, south, east, north]) => [[[west, south], [east, south], [east, north], [west, north], [west, south]]]) },
});

const { layers: ground } = mapStyle;
/** Under everything on the ground that has a name. */
const firstName = ground.findIndex((layer) => layer.type === 'symbol');
const water = ground.findIndex((layer) => layer.id === 'water');
export const WATER = ground[water].id;
export const NAMES = ground.slice(firstName).map(({ id }) => id);

type Photo = { id: string; tiles: string; bounds?: Bounds; minzoom?: number; maxzoom?: number };
const photoSource = ({ tiles, bounds }: Photo): SourceSpecification => ({ type: 'raster', tiles: [tiles], tileSize: 256, maxzoom: PHOTO_MAX_ZOOM, ...(bounds && { bounds }) });
const photoLayer = ({ id, tiles: _tiles, bounds: _bounds, ...zooms }: Photo): RasterLayerSpecification => ({ id, type: 'raster', source: id, layout: { visibility: 'none' }, ...zooms });
/** "satellite:3" is a piece of the satellite photos. */
const choiceOf = (layerId: string) => layerId.split(':')[0];

/**
 * Between these zooms the satellite photos are white beyond the US border. Browsers make that
 * see-through (blankPhoto.ts), which phones can't, so there only these boxes have photos.
 */
const WHITE_FROM = 7.5;
const WHITE_TO = 11.5;
const INSIDE_THE_US: Bounds[] = [
  [-125, 32.5, -114.8, 48.9],
  [-114.8, 31.3, -106.5, 48.9],
  [-106.5, 28.9, -95.2, 48.9],
  [-99.6, 25.8, -95.2, 28.9],
  [-95.2, 24.5, -89.5, 48.1],
  [-89.5, 24.5, -84.8, 47.4],
  [-84.8, 24.5, -82.6, 45.9],
  [-82.6, 24.5, -76.4, 43.3],
  [-76.4, 34, -71.5, 44.9],
  [-71.5, 41, -69.3, 45.3],
  [-69.3, 43, -67.8, 47.2],
  [-67.8, 44, -66.9, 45],
  [-161, 18.8, -154.7, 22.4],
  [-67.4, 17.8, -65.2, 18.6],
  [-168, 54, -141.1, 71.5],
  [-137.5, 56, -134, 59],
];
const satelliteInPieces: Photo[] = [
  { id: 'satellite:far', maxzoom: WHITE_FROM },
  ...INSIDE_THE_US.map((bounds, i) => ({ id: `satellite:${i}`, bounds, minzoom: WHITE_FROM, maxzoom: WHITE_TO })),
  { id: 'satellite:near', minzoom: WHITE_TO },
].map((piece) => ({ ...piece, tiles: BASE_PHOTOS.satellite }));

/** The whole map as it starts. `satellite` is where photos without the white come from, if anywhere. */
export function exploreStyle(satellite?: string): StyleSpecification {
  const photos: Photo[] = [...(satellite ? [{ id: 'satellite', tiles: satellite }] : satelliteInPieces), { id: 'topo', tiles: BASE_PHOTOS.topo }];
  return {
    ...mapStyle,
    sources: {
      ...mapStyle.sources,
      [ALL_TRAILS]: { type: 'vector', tiles: [apiAddress('/routes/tiles/{z}/{x}/{y}')], minzoom: TILES_FROM, maxzoom: TILES_TO },
      [IMPORTS]: { type: 'geojson', data: outlines([]) },
      [PINS]: { type: 'geojson', data: none },
      ...Object.fromEntries(photos.map((photo) => [photo.id, photoSource(photo)])),
    },
    layers: [
      ...ground.slice(0, water),
      park,
      ...ground.slice(water, firstName),
      ...photos.map(photoLayer),
      ...importLayers,
      trailLines,
      markedLine,
      trailDots,
      ...ground.slice(firstName),
      pinLayer,
    ],
  };
}

/** The layers that a choice hides. */
export const hiddenBy = (choice: MapChoice): Set<string> =>
  new Set([
    ...Object.keys(BASE_PHOTOS).filter((id) => id !== choice.base),
    // The printed map has its own names
    ...(choice.base === 'topo' ? NAMES : []),
    ...(choice.showsParks ? [] : [PARKS]),
    ...(choice.showsImports ? [] : [IMPORTS_FILL, IMPORTS]),
  ]);

/** The same style with a choice applied, for phones, where it can't be changed in place. */
export function chosenStyle(style: StyleSpecification, choice: MapChoice): StyleSpecification {
  const hidden = hiddenBy(choice);
  const color = trailColor(choice);
  const layers = style.layers.map((layer) => {
    const chosen = { ...layer, layout: { ...layer.layout, visibility: hidden.has(choiceOf(layer.id)) ? 'none' : 'visible' } };
    if (layer.id === LINES) chosen.paint = { ...layer.paint, 'line-color': color } as typeof layer.paint;
    if (layer.id === DOTS) chosen.paint = { ...layer.paint, 'circle-color': color } as typeof layer.paint;
    return chosen as LayerSpecification;
  });
  if (choice.base === 'standard') return { ...style, layers };
  // Photos would cover the parks, which are under the water on the drawn map
  const parks = layers.filter(({ id }) => id === PARKS);
  const others = layers.filter(({ id }) => id !== PARKS);
  others.splice(others.findIndex(({ id }) => id === IMPORTS_FILL), 0, ...parks);
  return { ...style, layers: others };
}
