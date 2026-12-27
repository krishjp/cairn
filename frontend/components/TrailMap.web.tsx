import React, { useEffect, useRef } from 'react';
import { StyleSheet, View } from 'react-native';
import maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import { mapStyle, nameLayer, NAMES_SOURCE, TILES_SOURCE, TILES_URL, TRAIL_SOURCE, trailLayers } from '../lib/mapStyle';
import { Bounds, boundsOf, MAP_PADDING, trailFeatures, TrailMapProps, ZOOM_STEP } from '../lib/trailMap';
import { ZoomButtons } from './ZoomButtons';

/** The map in browsers. TrailMap.tsx is the one for phones. */
export default function TrailMap(props: TrailMapProps) {
  const { line, places, start, end, routes, smooth, spot, pins } = props;
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  // The map outlives renders, so its handlers read the latest props from here
  const latest = useRef(props);
  latest.current = props;

  useEffect(() => {
    let created: maplibregl.Map;
    const trail = { type: 'geojson', data: trailFeatures(latest.current) };
    try {
      created = new maplibregl.Map({
        container: container.current!,
        // The phone library has its own copy of these types
        style: {
          ...mapStyle,
          sources: { ...mapStyle.sources, [TRAIL_SOURCE]: trail, [NAMES_SOURCE]: trail },
          layers: [...mapStyle.layers, ...trailLayers, nameLayer],
        } as maplibregl.StyleSpecification,
        bounds: boundsOf(line, latest.current.start, latest.current.end, latest.current.routes),
        fitBoundsOptions: { padding: MAP_PADDING },
        // PartMap shows the credit in full
        attributionControl: false,
        dragRotate: false,
        pitchWithRotate: false,
        touchPitch: false,
        // Both clicks of a double click would also choose a place
        doubleClickZoom: false,
        locale: { 'Map.Title': 'Map of the trail. The list has the same places.' },
      });
    } catch {
      latest.current.onFail(); // No WebGL
      return;
    }
    created.touchZoomRotate.disableRotation();
    created.keyboard.disableRotation();
    created.on('click', ({ lngLat }) => {
      const zoom = created.getZoom();
      const center = latest.current.onTap([lngLat.lng, lngLat.lat], zoom);
      if (center) created.easeTo({ center, zoom: zoom + ZOOM_STEP, duration: 300 });
    });
    const showView = () => latest.current.onView(created.getBounds().toArray().flat() as Bounds);
    created.on('moveend', showView);
    showView();
    // Missing tiles are expected without a connection, and the trail is drawn regardless
    created.on('error', () => {});
    const retryTiles = () => created.getSource<maplibregl.VectorTileSource>(TILES_SOURCE)?.setUrl(TILES_URL);
    window.addEventListener('online', retryTiles);
    map.current = created;
    return () => {
      window.removeEventListener('online', retryTiles);
      map.current = null;
      created.remove();
    };
  }, [line]);

  useEffect(() => {
    const update = () => map.current?.getSource<maplibregl.GeoJSONSource>(TRAIL_SOURCE)?.setData(trailFeatures({ line, places, start, end, routes, smooth, spot, pins }));
    if (map.current?.getSource(TRAIL_SOURCE)) update();
    else map.current?.once('styledata', update);
  }, [line, places, start, end, routes, smooth, spot, pins]);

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
