import React, { useMemo, useRef, useState } from 'react';
import { StyleSheet, View } from 'react-native';
import { Camera, CameraRef, GeoJSONSource, Layer, Map, MapRef } from '@maplibre/maplibre-react-native';
import { mapStyle, nameLayer, NAMES_SOURCE, TRAIL_SOURCE, trailLayers } from '../lib/mapStyle';
import { boundsOf, trailFeatures, TrailMapProps, ZOOM_STEP } from '../lib/trailMap';
import { ZoomButtons } from './ZoomButtons';

const PADDING = { top: 32, right: 32, bottom: 32, left: 32 };

/** The map on phones. TrailMap.web.tsx is the one for browsers. */
export default function TrailMap({ line, places, start, end, onTap, onView }: TrailMapProps) {
  const map = useRef<MapRef>(null);
  const camera = useRef<CameraRef>(null);
  const [initialViewState] = useState(() => ({ bounds: boundsOf(line, start, end), padding: PADDING }));
  const data = useMemo(() => trailFeatures({ line, places, start, end }), [line, places, start, end]);

  return (
    <View style={styles.fill}>
      <Map
        ref={map}
        style={styles.fill}
        mapStyle={mapStyle}
        touchRotate={false}
        touchPitch={false}
        // PartMap shows the credit in full
        attribution={false}
        logo={false}
        compass={false}
        // Android draws the other kind behind the sheet's window
        androidView="texture"
        onPress={async (event) => {
          const { lngLat } = event.nativeEvent;
          const zoom = await map.current?.getZoom();
          if (zoom === undefined) return;
          const center = onTap(lngLat, zoom);
          if (center) camera.current?.easeTo({ center, zoom: zoom + ZOOM_STEP, duration: 300 });
        }}
        onRegionDidChange={(event) => onView(event.nativeEvent.bounds)}
      >
        <Camera ref={camera} initialViewState={initialViewState} />
        <GeoJSONSource id={TRAIL_SOURCE} data={data}>
          {trailLayers.map((layer) => (
            <Layer key={layer.id} {...layer} />
          ))}
        </GeoJSONSource>
        <GeoJSONSource id={NAMES_SOURCE} data={data}>
          <Layer {...nameLayer} />
        </GeoJSONSource>
      </Map>
      <ZoomButtons
        onZoom={async (levels) => {
          const zoom = await map.current?.getZoom();
          if (zoom !== undefined) camera.current?.zoomTo(zoom + levels, { duration: 200 });
        }}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1 },
});
