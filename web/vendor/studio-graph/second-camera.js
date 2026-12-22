/** Small independent camera state for the graph's secondary 3D view. */
export class SecondCamera {
    angle = { yaw: 0, pitch: 0 };
    camera = { x: 0, y: 0, zoom: 1 };
    lastTick;
    reset() {
        this.angle.yaw = 0;
        this.angle.pitch = 0;
        this.camera.x = 0;
        this.camera.y = 0;
        this.camera.zoom = 1;
        this.lastTick = undefined;
    }
    /** Drag to pan, or rotate when pan is false. */
    move(dx, dy, pan) {
        if (!Number.isFinite(dx) || !Number.isFinite(dy))
            return;
        if (pan) {
            this.camera.x = clamp(this.camera.x + dx / this.camera.zoom, -10000, 10000);
            this.camera.y = clamp(this.camera.y + dy / this.camera.zoom, -10000, 10000);
        }
        else {
            this.angle.yaw = clamp(this.angle.yaw + dx * 0.01, -Math.PI, Math.PI);
            this.angle.pitch = clamp(this.angle.pitch - dy * 0.01, -1.56, 1.56);
        }
    }
    zoom(factor) {
        if (Number.isFinite(factor) && factor > 0)
            this.camera.zoom = clamp(this.camera.zoom * factor, 1, 100);
    }
    /** Apply a gentle idle orbit. Disabled motion also resets the time baseline. */
    tick(nowMs, orbit) {
        if (!Number.isFinite(nowMs))
            return;
        if (this.lastTick === undefined || nowMs < this.lastTick) {
            this.lastTick = nowMs;
            return;
        }
        const elapsed = Math.min(nowMs - this.lastTick, 100);
        this.lastTick = nowMs;
        if (orbit)
            this.angle.yaw = wrapYaw(this.angle.yaw + elapsed * 0.00012);
    }
}
function clamp(value, min, max) {
    return Math.max(min, Math.min(max, value));
}
function wrapYaw(value) {
    return ((value + Math.PI) % (2 * Math.PI) + 2 * Math.PI) % (2 * Math.PI) - Math.PI;
}
