# 强制更新与旧版吊销公告

**生效日期：2026-11-29**  
**唯一受支持版本：IPNexus v1.1.0（官方构建）**

## 1. 授权范围

自本公告生效之日起，IPNexus 只授权并只支持从以下两个官方页面获取的 **v1.1.0 最新官方构建**：

- GitHub：https://github.com/IAMMEZSH/IPNexus/releases/latest
- GitCode：https://gitcode.com/gcw_So3EkhfR/IPNexus/releases

任何其他来源的副本都不在授权范围内。

## 2. 旧版全部吊销

所有旧版本、旧安装包、旧标签、旧源码快照、旧镜像、二次打包、改名版、修改版，以及任何无法通过下方官方 SHA-256 校验的副本，自本公告生效之日起：

- **授权全部吊销**；
- **一律视为非官方盗版副本**；
- **不提供任何更新、升级、隧道、兼容、安全修复或技术支持**；
- **不得再以官方名义分发、镜像、转售或提供下载**。

官方不会为旧版保留下载入口、更新入口或兼容入口。继续使用旧版的风险和后果由使用者自行承担。

## 3. 强制更新

官方只维护最新版。用户必须更新到 v1.1.0 官方构建后才会获得支持。升级时保留 `data/` 与 `keys/` 目录即可保留数据与最高管理员密钥；不要从旧包中恢复程序文件。

旧版不具备强制更新校验；官方无法远程改写已经下载到他人设备上的旧副本。因此旧版只能被吊销授权并判定为盗版，不能被视为仍受支持的官方版本。

## 4. 官方 SHA-256（v1.1.0）

```text
d4bcc1844e83268c3cb9b97b59baf44d68ccf97be2d436241501f456845369ed  IPNexus-1.1.0.zip
fcaf3c4b5cff2d73210e0f69ef65b43a254c9ae34896c902e84498cf99f298e8  SHA256SUMS.txt
```

校验方法：

```text
sha256sum -c SHA256SUMS.txt
```

哈希不匹配的包不是官方构建，按盗版处理。

## 5. 唯一官方入口

- GitHub Releases：https://github.com/IAMMEZSH/IPNexus/releases
- GitCode Releases：https://gitcode.com/gcw_So3EkhfR/IPNexus/releases

除上述入口外，官方没有授权任何第三方下载站、网盘、镜像或代下载服务。

---

## English summary

Effective 2026-11-29, only the official IPNexus **v1.1.0** build is licensed and supported. Every earlier version, old package, old source snapshot, mirror, rebrand or modified copy is **revoked, unauthorized and treated as a pirated copy**, with no updates, tunnel service, compatibility or technical support. Verify the official SHA-256 values above. Old builds contain no forced-update gate, so they cannot be remotely modified after download; they are simply no longer authorized or supported.
