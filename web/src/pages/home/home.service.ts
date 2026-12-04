import { Service } from "@rabjs/react";

export type HomeChoice = {
  home_id: string;
  home_name: string;
};

export type Me = {
  user: { email: string; name: string } | null;
  xiaomi: { linked: boolean; home_id: string };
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
      return;
    }
    this.me = (await readJson(response)) as Me;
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
