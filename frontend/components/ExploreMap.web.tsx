import React, { useEffect, useImperativeHandle, useRef } from 'react';
import { StyleSheet, View } from 'react-native';
import maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import { Colors } from '../constants/Colors';
import { apiAddress } from '../lib/api';
import { ACTIVITY_MAX_ZOOM, ACTIVITY_TILES, addActivity } from '../lib/activity.web';
import { BASE_PHOTOS, type MapChoice, PHOTO_MAX_ZOOM } from '../lib/mapChoice';
import { mapStyle, TILES_SOURCE } from '../lib/mapStyle';
import type { Bounds } from '../lib/trailMap';
import { ZoomButtons } from './ZoomButtons';

/** A trail that was clicked. */
export interface MapTrail {
  id: number;
  name: string;
}

export interface ExploreMapHandle {
  show: (bounds: Bounds) => void;
}

interface Props {
  bounds: Bounds;
  choice: MapChoice;
  /** The trail to stand out. */
  marked: number | null;
  onMove: (bounds: Bounds) => void;
  /** The trails under a click: none, one, or several that share a path. */
  onPick: (trails: MapTrail[]) => void;
  onFail: () => void;
}

const ALL_TRAILS = 'all-trails';
const LINES = 'explore-lines';
const DOTS = 'explore-dots';
const MARKED = 'explore-marked';
const ACTIVITY = 'explore-activity';
const PARKS = 'explore-parks';
/** The server's tiles have dots up to zoom 7 and lines from 8. */
const LINES_FROM = 8;
const TILES_TO = 14;
/** Trails are thin, so a click this many pixels away still counts. */
const NEAR_PX = 6;
const MAX_ZOOM_TO_PLACE = 13;
const PADDING = 32;
/** Pale, so that it stands out from the greens of the ground and the activity, and from a photo. */
const TRAIL_COLOR = Colors.accent;
const MARKED_COLOR = '#D4E157';
/** Parks are fainter while activity is shown, which is green too. */
const PARK_OPACITY = 0.14;
const PARK_OPACITY_WITH_ACTIVITY = 0.05;

const trails = { source: ALL_TRAILS, 'source-layer': 'trails' } as const;
const round = { 'line-cap': 'round', 'line-join': 'round' } as const;
const isMarked = (id: number | null): maplibregl.FilterSpecification => ['==', ['id'], id ?? -1];

/** Parks under the trails, so that one without any stands out. */
const park: maplibregl.LayerSpecification = {
  id: PARKS,
  type: 'fill',
  source: TILES_SOURCE,
  'source-layer': 'park',
  paint: { 'fill-color': Colors.primary, 'fill-opacity': PARK_OPACITY },
};
const activity: maplibregl.LayerSpecification = { id: ACTIVITY, type: 'raster', source: ACTIVITY, layout: { visibility: 'none' }, paint: { 'raster-fade-duration': 150 } };
const photos = Object.entries(BASE_PHOTOS).map(([id, tiles]) => ({
  source: { type: 'raster', tiles: [tiles], tileSize: 256, maxzoom: PHOTO_MAX_ZOOM } as maplibregl.SourceSpecification,
  layer: { id, type: 'raster', source: id, layout: { visibility: 'none' } } as maplibregl.LayerSpecification,
}));
const layers: maplibregl.LayerSpecification[] = [
  { id: LINES, type: 'line', ...trails, minzoom: LINES_FROM, layout: round, paint: { 'line-color': TRAIL_COLOR, 'line-width': ['interpolate', ['linear'], ['zoom'], 8, 0.8, 12, 2, 16, 3.5] } },
  { id: MARKED, type: 'line', ...trails, minzoom: LINES_FROM, filter: isMarked(null), layout: round, paint: { 'line-color': MARKED_COLOR, 'line-width': ['interpolate', ['linear'], ['zoom'], 8, 3, 16, 7] } },
  {
    id: DOTS,
    type: 'circle',
    source: ALL_TRAILS,
    'source-layer': 'starts',
    maxzoom: LINES_FROM,
    paint: { 'circle-color': TRAIL_COLOR, 'circle-opacity': 0.75, 'circle-radius': ['interpolate', ['linear'], ['get', 'trails'], 1, 1.5, 20, 4] },
  },
];

const { layers: ground, sources } = mapStyle as maplibregl.StyleSpecification;
/** Under everything on the ground that has a name. */
const firstName = ground.findIndex((layer) => layer.type === 'symbol');
const water = ground.findIndex((layer) => layer.id === 'water');

/** Every trail on one map. In browsers only. */
export default function ExploreMap({ ref, ...props }: Props & { ref: React.Ref<ExploreMapHandle> }) {
  const { choice, marked } = props;
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  // The map outlives renders, so its handlers read the latest props from here
  const latest = useRef(props);
  latest.current = props;

  useEffect(() => {
    let created: maplibregl.Map;
    addActivity();
    try {
      created = new maplibregl.Map({
        container: container.current!,
        style: {
          ...(mapStyle as maplibregl.StyleSpecification),
          sources: {
            ...sources,
            [ALL_TRAILS]: { type: 'vector', tiles: [apiAddress('/routes/tiles/{z}/{x}/{y}')], maxzoom: TILES_TO },
            [ACTIVITY]: { type: 'raster', tiles: [ACTIVITY_TILES], tileSize: 256, maxzoom: ACTIVITY_MAX_ZOOM },
            ...Object.fromEntries(photos.map(({ source, layer }) => [layer.id, source])),
          },
          layers: [...ground.slice(0, water), park, ...ground.slice(water, firstName), ...photos.map(({ layer }) => layer), activity, ...layers, ...ground.slice(firstName)],
        },
        bounds: latest.current.bounds,
        fitBoundsOptions: { padding: PADDING, maxZoom: MAX_ZOOM_TO_PLACE },
        renderWorldCopies: false,
        // The screen shows the credit in full
        attributionControl: false,
        dragRotate: false,
        pitchWithRotate: false,
        touchPitch: false,
        locale: { 'Map.Title': 'Map of all trails. The list has the popular ones in view.' },
      });
    } catch {
      latest.current.onFail(); // No WebGL
      return;
    }
    created.touchZoomRotate.disableRotation();
    created.keyboard.disableRotation();
    const near = ({ x, y }: maplibregl.Point) =>
      created.isStyleLoaded() || created.getLayer(LINES)
        ? created.queryRenderedFeatures([[x - NEAR_PX, y - NEAR_PX], [x + NEAR_PX, y + NEAR_PX]], { layers: [LINES, DOTS] })
        : [];
    created.on('click', ({ point, lngLat }) => {
      const found = near(point);
      if (found.some((each) => each.layer.id === DOTS)) {
        created.easeTo({ center: lngLat, zoom: Math.max(LINES_FROM + 1, created.getZoom() + 2) });
        return;
      }
      const byId = new Map(found.map((each) => [Number(each.id), { id: Number(each.id), name: String(each.properties.name) }]));
      latest.current.onPick([...byId.values()]);
    });
    created.on('mousemove', ({ point }) => {
      created.getCanvas().style.cursor = near(point).length ? 'pointer' : '';
    });
    const showView = () => latest.current.onMove(created.getBounds().toArray().flat() as Bounds);
    created.on('moveend', showView);
    showView();
    // A missing tile leaves a hole in the map, and the rest still works
    created.on('error', () => {});
    map.current = created;
    return () => {
      map.current = null;
      created.remove();
    };
  }, []);

  useImperativeHandle(ref, () => ({
    show: (bounds) => map.current?.fitBounds(bounds, { padding: PADDING, maxZoom: MAX_ZOOM_TO_PLACE, duration: 800 }),
  }));

  useEffect(() => {
    const show = (id: string, isShown: boolean) => map.current?.setLayoutProperty(id, 'visibility', isShown ? 'visible' : 'none');
    const update = () => {
      for (const id of Object.keys(BASE_PHOTOS)) show(id, choice.base === id);
      // The printed map has its own names
      for (const { id } of ground.slice(firstName)) show(id, choice.base !== 'topo');
      show(ACTIVITY, choice.showsActivity);
      show(PARKS, choice.showsParks);
      // Photos would cover the parks, which are under the water on the drawn map
      map.current?.moveLayer(PARKS, choice.base === 'standard' ? ground[water].id : ACTIVITY);
      map.current?.setPaintProperty(PARKS, 'fill-opacity', choice.showsActivity ? PARK_OPACITY_WITH_ACTIVITY : PARK_OPACITY);
      const color = choice.base === 'topo' ? Colors.background : TRAIL_COLOR;
      map.current?.setPaintProperty(LINES, 'line-color', color);
      map.current?.setPaintProperty(DOTS, 'circle-color', color);
      map.current?.setFilter(MARKED, isMarked(marked));
    };
    if (map.current?.getLayer(ACTIVITY)) update();
    else map.current?.once('styledata', update);
  }, [choice, marked]);

  return (
    <View style={styles.fill}>
      <div ref={container} style={{ position: 'absolute', inset: 0 }} />
      <ZoomButtons onZoom={(levels) => map.current?.zoomTo(map.current.getZoom() + levels, { duration: 200 })} />
    </View>
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1 },
});
