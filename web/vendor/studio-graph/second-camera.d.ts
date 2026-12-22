/** Small independent camera state for the graph's secondary 3D view. */
export declare class SecondCamera {
    readonly angle: {
        yaw: number;
        pitch: number;
    };
    readonly camera: {
        x: number;
        y: number;
        zoom: number;
    };
    private lastTick;
    reset(): void;
    /** Drag to pan, or rotate when pan is false. */
    move(dx: number, dy: number, pan: boolean): void;
    zoom(factor: number): void;
    /** Apply a gentle idle orbit. Disabled motion also resets the time baseline. */
    tick(nowMs: number, orbit: boolean): void;
}
