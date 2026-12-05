import { Service } from "@rabjs/react";

export type HomeChoice = {
  home_id: string;
  home_name: string;
};

export type Me = {
  user: { email: string; name: string } | null;
  xiaomi: { linked: boolean; home_id: string };
};

export type DeviceRow = {
  did: string;
  name: string;
  room: string;
  online: boolean;
};

async function readJson(response: Response): Promise<Record<string, unknown>> {
  const text = await response.text();
  if (text === "") return {};
  return JSON.parse(text) as Record<string, unknown>;
}

export class HomeService extends Service {
  me: Me | null = null;
  enabled = false;
  redirect = "";
  homes: HomeChoice[] = [];
  devices: DeviceRow[] = [];

  setRedirect(value: string) {
    this.redirect = value;
  }

  async load() {
    const status = await fetch("/api/auth/oidc/status");
    const statusBody = await readJson(status);
    this.enabled = statusBody.enabled === true;
    const response = await fetch("/api/me", { credentials: "include" });
    if (response.status === 401) {
      this.me = null;
      this.devices = [];
      return;
    }
    this.me = (await readJson(response)) as Me;
    const linked = this.me.xiaomi.linked && this.me.xiaomi.home_id !== "pending";
    if (linked) {
      await this.loadDevices();
    } else {
      this.devices = [];
    }
  }

  async loadDevices() {
    const response = await fetch("/api/devices", { credentials: "include" });
    const body = await readJson(response);
    if (!response.ok) {
      const error = body.error as { message?: string } | undefined;
      throw new Error(error?.message || "设备列表没有取到");
    }
    const rows = Array.isArray(body.devices) ? body.devices : [];
    this.devices = rows.map((row) => {
      const item = row as Record<string, unknown>;
      return {
        did: String(item.did ?? ""),
        name: String(item.name ?? ""),
        room: String(item.room ?? ""),
        online: item.online === true,
      };
    });
  }

  async startXiaomi() {
    const response = await fetch("/api/xiaomi/begin", {
      method: "POST",
      credentials: "include",
    });
    const body = await readJson(response);
    if (typeof body.url === "string") {
      window.location.assign(body.url);
      return;
    }
    throw new Error("没有拿到小米授权地址");
  }

  async finishXiaomi() {
    const response = await fetch("/api/xiaomi/finish", {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ redirect: this.redirect }),
    });
    const body = await readJson(response);
    if (!response.ok) {
      throw new Error("授权没有完成");
    }
    const listed = body.choose_home;
    if (Array.isArray(listed)) {
      this.homes = listed as HomeChoice[];
      return;
    }
    await this.load();
  }

  async pickHome(homeId: string) {
    await fetch("/api/xiaomi/home", {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ home_id: homeId }),
    });
    this.homes = [];
    await this.load();
  }
}
