import { geoEquirectangular, geoPath } from "d3-geo";
import { feature } from "topojson-client";
import type { GeometryCollection, Topology } from "topojson-specification";
import land from "world-atlas/land-110m.json";

/** [lon, lat] of every grid cell on land between 50°S and 78°N. Browser only: rasterises the land mask on a canvas. */
export function landGrid(step = 0.75): [number, number][] {
  const w = 1440, h = 720, c = document.createElement("canvas");
  c.width = w; c.height = h;
  const x = c.getContext("2d", { willReadFrequently: true });
  if (!x) return [];
  const topo = land as unknown as Topology<{ land: GeometryCollection }>;
  x.beginPath();
  geoPath(geoEquirectangular().scale(w / (2 * Math.PI)).translate([w / 2, h / 2]), x)(feature(topo, topo.objects.land));
  x.fill();
  const px = x.getImageData(0, 0, w, h).data;
  const out: [number, number][] = [];
  for (let lat = -50; lat <= 78; lat += step) {
    for (let lon = -180; lon < 180; lon += step) {
      const X = ((Math.round((lon + 180) / 360 * w) % w) + w) % w, Y = Math.round((90 - lat) / 180 * h);
      if (Y >= 0 && Y < h && px[(Y * w + X) * 4 + 3] > 0) out.push([lon, lat]);
    }
  }
  return out;
}
