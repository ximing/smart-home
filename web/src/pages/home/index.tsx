import { useEffect } from "react";
import { bindServices, observer, useService } from "@rabjs/react";
import { HomeService } from "./home.service";

const DeviceList = observer(function DeviceList({ home }: { home: HomeService }) {
  const rooms: string[] = [];
  for (const device of home.devices) {
    const room = device.room || "未分区";
    if (!rooms.includes(room)) rooms.push(room);
  }
  return (
    <section>
      {rooms.map((room) => (
        <div className="room" key={room}>
          <h2>{room}</h2>
          {home.devices
            .filter((device) => (device.room || "未分区") === room)
            .map((device) => (
              <div className="device" key={device.did}>
                <span>{device.name || device.did}</span>
                <span className={device.online ? "online" : "offline"}>
                  {device.online ? "在线" : "离线"}
                </span>
              </div>
            ))}
        </div>
      ))}
    </section>
  );
});

const HomeContent = observer(function HomeContent() {
  const home = useService(HomeService);

  useEffect(() => {
    void home.load().catch(() => undefined);
  }, [home]);

  const me = home.me;

  return (
    <main>
      <h1>家里</h1>
      {me && me.user ? (
        <>
          <p>
            {me.user.name || me.user.email} 已登录。
            {me.xiaomi.linked
              ? ` 小米家庭 ${me.xiaomi.home_id || "还没选定"}。`
              : " 还没有授权小米。"}
          </p>
          {!me.xiaomi.linked || me.xiaomi.home_id === "pending" ? (
            <>
              <div className="row">
                <button
                  type="button"
                  disabled={home.$model.startXiaomi.loading}
                  onClick={() => {
                    void home.startXiaomi().catch(() => undefined);
                  }}
                >
                  去小米授权
                </button>
              </div>
              <p>授权完成后，把浏览器地址栏里的整段地址贴回来。小米只会把结果送到它自己的回调页。</p>
              <textarea
                value={home.redirect}
                onChange={(event) => home.setRedirect(event.target.value)}
              />
              <div className="row">
                <button
                  type="button"
                  disabled={home.$model.finishXiaomi.loading}
                  onClick={() => {
                    void home.finishXiaomi().catch(() => undefined);
                  }}
                >
                  完成授权
                </button>
              </div>
            </>
          ) : null}
          {home.devices.length > 0 ? <DeviceList home={home} /> : null}
          {home.$model.load.loading && me?.xiaomi.linked ? <p>正在读取设备。</p> : null}
          {home.homes.map((choice) => (
            <div className="row" key={choice.home_id}>
              <button
                type="button"
                className="secondary"
                disabled={home.$model.pickHome.loading}
                onClick={() => {
                  void home.pickHome(choice.home_id).catch(() => undefined);
                }}
              >
                {choice.home_name || choice.home_id}
              </button>
            </div>
          ))}
          <div className="row">
            <a href="/api/auth/logout">退出</a>
          </div>
        </>
      ) : (
        <>
          <p>先用统一账号登录，然后再授权小米。</p>
          {home.$model.load.loading ? null : home.enabled ? (
            <div className="row">
              <a href="/api/auth/oidc/start">
                <button type="button">使用统一账号登录</button>
              </a>
            </div>
          ) : (
            <p>统一登录还没有配置。</p>
          )}
        </>
      )}
      {home.$model.load.loading ? <p>正在确认登录状态。</p> : null}
      {home.$model.startXiaomi.loading ? <p>正在获取小米授权地址。</p> : null}
      {home.$model.finishXiaomi.loading ? <p>正在完成授权。</p> : null}
      {home.$model.pickHome.loading ? <p>正在保存所选家庭。</p> : null}
      {home.$model.load.error ? <p className="error">{home.$model.load.error.message}</p> : null}
      {home.$model.startXiaomi.error ? (
        <p className="error">{home.$model.startXiaomi.error.message}</p>
      ) : null}
      {home.$model.finishXiaomi.error ? (
        <p className="error">{home.$model.finishXiaomi.error.message}</p>
      ) : null}
      {home.$model.pickHome.error ? (
        <p className="error">{home.$model.pickHome.error.message}</p>
      ) : null}
    </main>
  );
});

export const HomePage = bindServices(HomeContent, [HomeService]);
