import * as THREE from "three";

/** Seconds a mark takes from one end of a tunnel to the other. */
const CROSSING = 5;
const MARKS = 2;

/**
 * Slow marks along the tunnels recorded as connected, evenly spaced and all at
 * one speed: they show direction and state, and stand for no measured traffic.
 */
export class Flow {
  private mesh: THREE.InstancedMesh | null = null;
  private frame = 0;

  constructor(private readonly scene: THREE.Scene) {}

  show(tunnels: ((t: number) => THREE.Vector3 | null)[], color: string) {
    this.stop();
    if (tunnels.length === 0) return;
    const mesh = new THREE.InstancedMesh(
      new THREE.SphereGeometry(1.15, 10, 8),
      new THREE.MeshBasicMaterial({ color }),
      tunnels.length * MARKS,
    );
    mesh.raycast = () => {};
    mesh.frustumCulled = false;
    const matrix = new THREE.Matrix4();
    const nowhere = new THREE.Matrix4().makeScale(0, 0, 0);
    const tick = (now: number) => {
      tunnels.forEach((along, index) => {
        for (let mark = 0; mark < MARKS; mark++) {
          const point = along((now / 1000 / CROSSING + mark / MARKS) % 1);
          mesh.setMatrixAt(index * MARKS + mark, point ? matrix.makeTranslation(point) : nowhere);
        }
      });
      mesh.instanceMatrix.needsUpdate = true;
      this.frame = requestAnimationFrame(tick);
    };
    this.mesh = mesh;
    this.scene.add(mesh);
    tick(performance.now());
  }

  stop() {
    cancelAnimationFrame(this.frame);
    if (!this.mesh) return;
    this.scene.remove(this.mesh);
    this.mesh.geometry.dispose();
    (this.mesh.material as THREE.Material).dispose();
    this.mesh.dispose();
    this.mesh = null;
  }
}

type At = () => THREE.Vector3 | null;

/**
 * Brief, one-off motion laid over the graph. Each effect answers something that
 * happened (a selection, a route traced, a record that changed) and then removes
 * itself. Nothing here loops, so nothing suggests traffic.
 */
export class Effects {
  private readonly live = new Map<THREE.Object3D, () => void>();

  constructor(private readonly scene: THREE.Scene) {}

  /** A ring that opens around a point and fades. */
  pulse(at: At, color: string, camera: () => THREE.Camera) {
    const mesh = new THREE.Mesh(
      new THREE.RingGeometry(0.94, 1, 64),
      new THREE.MeshBasicMaterial({ color, transparent: true, side: THREE.DoubleSide, depthWrite: false }),
    );
    this.play(mesh, 900, (t) => {
      const point = at();
      mesh.visible = point !== null;
      if (point) mesh.position.copy(point);
      mesh.quaternion.copy(camera().quaternion);
      mesh.scale.setScalar(8 + 30 * (1 - (1 - t) ** 3));
      mesh.material.opacity = 0.9 * (1 - t);
    });
  }

  /** One marker walks the route from start to end, hop by hop. */
  trace(legs: ((t: number) => THREE.Vector3 | null)[], color: string) {
    this.stop("trace");
    if (legs.length === 0) return;
    const mesh = new THREE.Mesh(new THREE.SphereGeometry(2.6, 16, 12), new THREE.MeshBasicMaterial({ color }));
    mesh.name = "trace";
    this.play(mesh, legs.length * 600, (t) => {
      const along = Math.min(t * legs.length, legs.length - 1e-6);
      const point = legs[Math.floor(along)](along % 1);
      mesh.visible = point !== null;
      if (point) mesh.position.copy(point);
    });
  }

  stop(name?: string) {
    for (const [object, end] of [...this.live]) if (!name || object.name === name) end();
  }

  private play(mesh: THREE.Mesh, duration: number, step: (t: number) => void) {
    let frame = 0;
    const start = performance.now();
    // Hovering or clicking must go to the graph, not to the effect.
    mesh.raycast = () => {};
    const end = () => {
      cancelAnimationFrame(frame);
      this.scene.remove(mesh);
      mesh.geometry.dispose();
      (mesh.material as THREE.Material).dispose();
      this.live.delete(mesh);
    };
    const tick = (now: number) => {
      const t = Math.max(0, (now - start) / duration);
      if (t >= 1) return end();
      step(t);
      frame = requestAnimationFrame(tick);
    };
    this.live.set(mesh, end);
    this.scene.add(mesh);
    step(0);
    frame = requestAnimationFrame(tick);
  }
}
