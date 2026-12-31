import React, { useImperativeHandle, useMemo, useRef, useState } from 'react';
import { StyleSheet, View } from 'react-native';
import { Camera, type CameraRef, GeoJSONSource, Layer, Map, type MapRef } from '@maplibre/maplibre-react-native';
import {
  CARD_ROOM, chosenStyle, DOT_ZOOM, DOTS, type ExploreMapProps, exploreStyle, IMPORTS, isMarked, LINES, LINES_FROM, markedLine, MAX_ZOOM_TO_PLACE, outlines, PADDING, pinFeatures, pinLayer, PINS,
} from '../lib/exploreStyle';
import { ZoomButtons } from './ZoomButtons';

/** How far from a trail a finger may land, in points. */
const NEAR = 14;
const EASE_MS = 800;
const padding = { top: PADDING, right: PADDING, bottom: PADDING, left: PADDING };

const { sources, layers, ...rest } = exploreStyle();
/** These change while the map is shown, so they are drawn over it below. */
const { [PINS]: _pins, ...lasting } = sources;
const base = { ...rest, sources: lasting, layers: layers.filter(({ id }) => id !== PINS && id !== markedLine.id) };

/** Every trail on one map, on phones. ExploreMap.web.tsx is the one for browsers. */
export default function ExploreMap({ ref, bounds, choice, imports, pins, marked, onMove, onPick, onFail }: ExploreMapProps) {
  const map = useRef<MapRef>(null);
  const camera = useRef<CameraRef>(null);
  const [initialViewState] = useState(() => ({ bounds, padding }));
  const style = useMemo(() => {
    const chosen = chosenStyle(base, choice);
    return { ...chosen, sources: { ...chosen.sources, [IMPORTS]: { type: 'geojson' as const, data: outlines(imports) } } };
  }, [choice, imports]);
  const pinned = useMemo(() => pinFeatures(pins, marked), [pins, marked]);

  useImperativeHandle(ref, () => ({
    show: (to, underCard) => {
      const [west, south, east, north] = to;
      const span = Math.max(east - west, north - south);
      // A single place has no size to fit
      if (span < 0.01) camera.current?.easeTo({ center: [(west + east) / 2, (south + north) / 2], zoom: MAX_ZOOM_TO_PLACE, duration: EASE_MS });
      else camera.current?.fitBounds(to, { padding: { ...padding, top: underCard ? CARD_ROOM : PADDING }, duration: EASE_MS });
    },
  }));

  return (
    <View style={styles.fill}>
      <Map
        ref={map}
        style={styles.fill}
        mapStyle={style}
        touchRotate={false}
        touchPitch={false}
        // The screen shows the credit in full
        attribution={false}
        logo={false}
        compass={false}
        androidView="texture"
        onPress={async (event) => {
          const { lngLat, point: [x, y] } = event.nativeEvent;
          const near = (layer: string) => map.current!.queryRenderedFeatures([[x - NEAR, y - NEAR], [x + NEAR, y + NEAR]], { layers: [layer] });
          const pinsHere = await near(PINS);
          if (pinsHere.length) {
            onPick(pinsHere.map(({ properties }) => ({ id: Number(properties?.id), name: String(properties?.name) })));
            return;
          }
          if ((await near(DOTS)).length) {
            const zoom = await map.current!.getZoom();
            camera.current?.easeTo({ center: lngLat, zoom: Math.max(LINES_FROM + 1, zoom + DOT_ZOOM), duration: 300 });
            return;
          }
          // One trail can be there in several pieces
          const names = Object.fromEntries((await near(LINES)).map((each) => [Number(each.id), String(each.properties?.name)]));
          onPick(Object.entries(names).map(([id, name]) => ({ id: Number(id), name })));
        }}
        onRegionDidChange={(event) => onMove(event.nativeEvent.bounds, event.nativeEvent.zoom)}
        onDidFailLoadingMap={onFail}
      >
        <Camera ref={camera} initialViewState={initialViewState} />
        <Layer {...markedLine} filter={isMarked(marked)} />
        <GeoJSONSource id={PINS} data={pinned}>
          <Layer {...pinLayer} />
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
