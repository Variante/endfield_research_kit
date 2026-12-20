// Assets page behavior contract (webui/README.md links here; evidence limits
// are in memory/webui/assets.md).
//   * Search plus filter sections basic, category, type, source and sort. The
//     detail pane owns image/video/text preview with a selectable preview
//     background, an OBJ/FBX model canvas with mesh stats, material,
//     reference and related-asset lists, copy-path and download actions, and
//     ?asset= deep links. Exported JSON is not listed: every such document is
//     a Data-page store row, and a material links to its Data-page document.
//   * The Table owner fact comes from the optional data/assets/table_owners.json
//     and names the exported table row whose asset-bearing field holds this
//     asset's exact normalized stem. No such row means no owner; a shared name
//     prefix never produces one, and an absent sidecar only removes the fact.
//   * The Prefab owner fact comes from the optional
//     data/assets/prefab_owners.json, keyed by the shown file's exact PathID:
//     the bundle asset (prefab, environment or VFX asset) whose serialized
//     component field references this image. It proves the reference, not
//     that the image is visible at runtime.
//   * Filter chip counts are totals over grouped entries. Their tooltips and
//     the empty-list message explain why combined filters can return no rows.
//     Size/name sorts span all matches in a flat list; path browsing retains
//     source folders. Explicit sorts take precedence over search relevance.
//     Variant groups sum their file bytes, including when led by a Sprite crop.
//   * FBX matching with instance labels, placement, pose and bind matrices
//     excluded (`fc`),
//     or byte-identical files (`h`), shares one preview and all resource paths.
//     Pose/bind differences are selectable variants; path/name aliases share
//     each variant. Every original file has its own download.
//   * A Sprite index entry with `crop` (its texture's path) has no file and no
//     `s`; the page shows its pixel size and a Cropped from fact. Every page
//     still links to .../game/Unity/Sprite/<name>.png: serve.py answers with
//     the crop document (application/vnd.endfield.sprite-crop+json), or with
//     AnimeStudio's PNG from game/Sprite.sqlite after a debug export, and
//     sprite_worker.js renders the crop from the texture PNG so the pixels,
//     transparent ones included, equal AnimeStudio's. Without the worker (no
//     secure context) Sprite images do not display.
(() => {
  const ASSET_GROUP_ROW_H = 28;
  const ASSET_ITEM_ROW_H = 70;
  const ASSET_OVERSCAN_PX = 240;
  const DEFAULT_PREVIEW_BACKGROUND = "#0b1015";
  const DEFAULT_MODEL_COLOR = "#5c99db";
  const PREVIEW_BG_STORAGE_KEY = "asset_browser_preview_background";
  const FILTER_PANEL_STORAGE_KEY = "asset_browser_filters_collapsed";
  const UI_LOCALE_STORAGE_KEY = "webui_ui_locale";
  const MOBILE_LAYOUT_QUERY = "(max-width: 760px)";
  const AVAILABLE_VIEWS = new Set([
    "story",
    "characters",
    "gameplay",
    "audio",
    "map",
    "assets",
    "reference",
    "updates",
    "recovery",
    "data-inspector",
  ]);
  const DEBUG_ONLY_VIEWS = new Set(["recovery"]);
  const DEBUG_VIEW_FALLBACKS = Object.freeze({ recovery: "story" });
  // Facet value for files directly under the export root (empty source).
  const ROOT_SOURCE = "(root)";
  const SHARED_ASSET_NAME_PREFIXES = new Set(["S", "T", "P", "M"]);
  const MODEL_PREFIX_RE = /^([A-Z])_(.+)$/;
  const MODEL_UNPATTERNED_OBJ_GROUP = Object.freeze({
    key: "__obj_unpatterned__",
    label: "Unpatterned OBJ",
    raw: "Numeric or nonstandard OBJ names",
  });
  const MODEL_CATEGORY_LABELS = Object.freeze({
    "model-unpatterned-obj": "Unpatterned OBJ",
    "model-boss": "Model Boss",
    "model-monster": "Model Monster",
    "model-npc": "Model NPC",
    "model-character": "Model Character",
    "model-weapon": "Model Weapon",
    "model-fx": "Model FX",
    "model-factory": "Model Factory",
    "model-building": "Model Building",
    "model-environment": "Model Environment",
    "model-ui": "Model UI",
  });
  const MODEL_SEMANTIC_CATEGORY_RULES = Object.freeze([
    { category: "model-boss", tokens: ["boss"] },
    { category: "model-monster", tokens: ["monster", "enemy", "eny"] },
    { category: "model-npc", tokens: ["npc"] },
    { category: "model-character", tokens: ["actor", "char", "character"] },
    { category: "model-weapon", tokens: ["wpn", "weapon"] },
    { category: "model-fx", tokens: ["fx", "vfx", "lightning", "smoke"] },
    { category: "model-factory", tokens: ["fac", "factory", "grid", "belt", "miner", "pump", "powerpole", "electricwire"] },
    { category: "model-building", tokens: ["build", "building", "module"] },
    { category: "model-environment", tokens: ["hlod0", "hlod1", "hlod2", "hlod3", "mod", "imod", "prop", "iprop", "cprop", "tree", "bush", "rock", "grass", "water", "terrain"] },
    { category: "model-ui", tokens: ["ui"] },
  ]);
  const KNOWN_TEXTURE_SUFFIXES = new Set([
    "A", "AO", "B", "BC", "C", "D", "DA", "DIFF", "DIFFUSE", "DISP",
    "E", "EM", "EMI", "EMISSIVE", "G", "GL", "GLOSS", "H", "HM", "ID",
    "M", "MA", "MASK", "MC", "MSK", "N", "NH", "NM", "NORMAL", "NRM",
    "O", "OP", "ORM", "P", "PACK", "R", "RM", "ROUGH", "ROUGHNESS",
    "S", "SM", "SPEC", "ST", "T",
  ]);
  const {
    $,
    $$,
    applyTemplate,
    escapeHtml,
    exportFullHref,
    normalizeUiLocale,
    splitPathIdExportStem,
    relRequiresPathIdExportName,
    storageGet,
    storageSet,
  } = window.WebUI;
  const ASSET_UI_TEXTS = {
    zh: {
      showFilters: "\u663e\u793a\u7b5b\u9009",
      hideFilters: "\u9690\u85cf\u7b5b\u9009",
      title: "\u89c6\u89c9\u8d44\u4ea7",
      countLabel: "\u9879\u8d44\u6e90",
      basicFilters: "\u57fa\u7840\u7b5b\u9009",
      searchPlaceholder: "搜索路径 / 名称 / 文件夹 / 分组 / 证据",
      type: "\u7c7b\u578b",
      category: "\u5206\u7c7b",
      source: "\u6765\u6e90",
      sort: "\u6392\u5e8f",
      sortPath: "\u8def\u5f84 (A-Z)",
      sortSizeDesc: "\u6587\u4ef6\u5927\u5c0f\u4ece\u5927\u5230\u5c0f",
      sortSizeAsc: "\u6587\u4ef6\u5927\u5c0f\u4ece\u5c0f\u5230\u5927",
      sortName: "\u6587\u4ef6\u540d (A-Z)",
      reset: "\u91cd\u7f6e\u7b5b\u9009",
      filterCountHint: "\u6570\u91cf\u4e3a\u5168\u90e8\u8d44\u6e90\u6761\u76ee\u7684\u603b\u6570\u3002\u7c7b\u578b\u3001\u5206\u7c7b\u548c\u6765\u6e90\u7b5b\u9009\u9700\u540c\u65f6\u6ee1\u8db3\u3002 无可绘制面的 OBJ 默认隐藏，开启对应标签后显示。",
      noMatchingAssets: "\u6ca1\u6709\u8d44\u6e90\u7b26\u5408\u5f53\u524d\u641c\u7d22\u548c\u7b5b\u9009\u3002\u6807\u7b7e\u6570\u91cf\u4e3a\u5168\u90e8\u8d44\u6e90\u6761\u76ee\u7684\u603b\u6570\u3002\u8bf7\u6e05\u7a7a\u641c\u7d22\u6216\u91cd\u7f6e\u7b5b\u9009\u3002 查看无可绘制面的模型需开启对应标签。",
      listUnit: "\u6761\u76ee",
      empty: "\u4ece\u5de6\u4fa7\u9009\u62e9\u4e00\u4e2a\u5bfc\u51fa\u8d44\u6e90\u3002",
      openRawFile: "\u6253\u5f00\u539f\u59cb\u6587\u4ef6",
      downloadCurrentFile: "\u4e0b\u8f7d\u5f53\u524d\u6587\u4ef6",
      copyRelativePath: "\u590d\u5236\u76f8\u5bf9\u8def\u5f84",
      copiedPath: "\u5df2\u590d\u5236\u8def\u5f84",
      copyFailed: "\u590d\u5236\u5931\u8d25",
      preview: "\u9884\u89c8",
      previewBackground: "\u80cc\u666f",
      modelColor: "模型颜色",
      modelOnly: "仅显示模型",
      modelLodBest: "各部件最高细节",
      modelRecovery: "导出完整性",
      modelRecoveryGap: "已导出 {exported}/{expected} 个源网格实例。部分引用的网格数据尚未找到。",
      modelEmission: "显示发光",
      modelGameShading: "游戏着色",
      modelGameShadingHelp: "使用按名称关联的候选材质近似角色概览或场景着色。WebGL2 可使用面部阴影、发丝和服装高光贴图。关闭则使用通用预览光照。",
      modelEmissionHelp: "开启材质发光；强光可能遮住表面细节。关闭可查看原有贴图和形状。",
      previewBackgroundCustom: "\u81ea\u5b9a\u4e49\u80cc\u666f\u8272",
      previewBackgroundPreset: "\u80cc\u666f\u8272 {color}",
      previewPlaceholder: "\u9884\u89c8\u4f1a\u663e\u793a\u5728\u8fd9\u91cc\u3002",
      inspector: "\u8d44\u6e90\u68c0\u67e5\u5668",
      relatedFiles: "\u76f8\u5173\u6587\u4ef6",
      lodVariants: "\u53d8\u4f53",
      linkedMaterials: "\u5173\u8054\u6750\u8d28",
      linkedTextures: "\u5173\u8054\u8d34\u56fe",
      referencedBy: "\u5f15\u7528\u6b64\u8d44\u6e90\u7684\u6587\u4ef6",
      modelStats: "\u6a21\u578b\u7edf\u8ba1",
      images: "\u56fe\u7247",
      models: "\u6a21\u578b",
      videos: "\u89c6\u9891",
      rootFolder: "(\u6839\u76ee\u5f55)",
      none: "(\u65e0)",
      unresolved: "\u672a\u89e3\u6790",
      variantsCount: "{count} \u4e2a\u53d8\u4f53",
      copiesCount: "{count} \u4e2a\u526f\u672c",
      assetIndexError: "\u65e0\u6cd5\u52a0\u8f7d\u8d44\u6e90\u7d22\u5f15: {error}",
      relatedMeta: "{kind} / {size}",
      factKind: "\u7c7b\u578b",
      factSource: "\u6765\u6e90",
      factFolder: "\u5206\u7ec4",
      factAssetPath: "\u8d44\u6e90\u8def\u5f84",
      factAssetPaths: "\u8d44\u6e90\u8def\u5f84",
      factResourceFiles: "\u8d44\u6e90\u6587\u4ef6",
      factVariantDifferences: "变体差异",
      fbxPoseDifferences: "包含位置、姿态或蒙皮绑定差异。",
      modelObjects: "\u5bf9\u8c61\uff08{count}\uff09",
      animationLabel: "动画",
      animationSearch: "搜索动画片段",
      animationNone: "静止姿势",
      animationPlay: "播放",
      animationPause: "暂停",
      animationCenter: "居中",
      animationCenterTitle: "把视角中心移到当前姿势的模型上",
      animationLoading: "正在解码动画…",
      animationCoverage: "{name}：{matched}/{tracks} 个轨道绑定到模型，{frames} 帧，{rate} fps",
      animationNoMatch: "{name}：没有轨道绑定到此模型的节点。",
      animationUnavailable: "动画需要通过 serve.py 访问本地游戏数据：{reason}",
      animationResults: "{count} 个片段",
      animationController: "控制器 {name}：{states} 个状态",
      animationControllerResults: "控制器 {name}：{states} 个状态；搜索 {count} 个片段",
      animationTemplateBinding: "实体模板 {templates} 运行时指定",
      animationTemplateUnbound: "未绑定模板控制器：{reason}",
      animationSearchGroup: "名称搜索",
      animationDefaultState: "默认",
      modelLod: "LOD {lod}",
      modelLodShared: "\u6240\u6709 LOD",
      modelObjectVfx: "\u7279\u6548",
      modelObjectPrefabOff: "\u9884\u5236\u4f53\u5173\u95ed",
      modelObjectShadow: "\u9634\u5f71",
      modelObjectShadowProxy: "\u9634\u5f71\u4ee3\u7406",
      factSize: "\u5927\u5c0f",
      factCropOf: "\u88c1\u5207\u81ea",
      factCopies: "\u526f\u672c",
      factHash: "\u54c8\u5e0c",
      factSameHashFiles: "\u76f8\u540c\u54c8\u5e0c\u6587\u4ef6",
      factLodVariants: "\u53d8\u4f53",
      factSelectedRawFile: "\u5f53\u524d\u539f\u59cb\u6587\u4ef6",
      factLodSet: "\u7ec4\u5185\u6587\u4ef6",
      factRelativePath: "\u76f8\u5bf9\u8def\u5f84",
      factImageCategory: "\u56fe\u7247\u5206\u7c7b",
      factModelTags: "\u6a21\u578b\u6807\u7b7e",
      factTextureRole: "\u8d34\u56fe\u89d2\u8272",
      factLod: "LOD",
      factFamily: "\u7cfb\u5217",
      factTableOwner: "\u8868\u5f52\u5c5e",
      factPrefabOwner: "\u9884\u5236\u4f53\u5f52\u5c5e",
      factPreviewProxy: "\u5ba1\u9605\u4ee3\u7406",
      categoryOther: "\u5176\u4ed6",
      textureRoleMaterial: "\u6750\u8d28 / \u5f15\u64ce\u8d34\u56fe",
      textureRoleRegular: "\u5e38\u89c4\u56fe\u7247",
      materialJson: "{name}.json",
      openInDataPage: "\u5728\u6570\u636e\u9875\u6253\u5f00",
      relationTextureResolved: "{slots} / {name}",
      relationTextureUnresolved: "{slots} / {name} / \u672a\u89e3\u6790",
      relationMaterial: "\u6750\u8d28 / {slots}",
      relationModel: "\u6a21\u578b",
      imageRgb: "\u5ffd\u7565\u900f\u660e\u5ea6 / RGB",
      loadingImagePreview: "\u6b63\u5728\u52a0\u8f7d\u56fe\u7247\u9884\u89c8...",
      imagePreviewUnavailable: "\u65e0\u6cd5\u9884\u89c8\u8fd9\u5f20\u56fe\u7247\u3002",
      rawLinkAvailable: "\u4e0a\u65b9\u4ecd\u53ef\u6253\u5f00\u539f\u59cb\u6587\u4ef6\u3002",
      imagePixels: "{width} x {height} \u50cf\u7d20",
      loadingVideoPreview: "\u6b63\u5728\u52a0\u8f7d\u89c6\u9891\u9884\u89c8...",
      videoPreviewUnavailable: "\u65e0\u6cd5\u9884\u89c8\u8fd9\u4e2a\u89c6\u9891\u3002",
      videoDuration: "\u65f6\u957f {duration}",
      filePreviewUnavailable: "\u6b64\u6587\u4ef6\u6ca1\u6709\u53ef\u7528\u7684\u9875\u5185\u9884\u89c8\u3002",
      loadingObjPreview: "\u6b63\u5728\u52a0\u8f7d OBJ \u9884\u89c8...",
      loadingFbxSummary: "\u6b63\u5728\u8bfb\u53d6 FBX \u7ed3\u6784...",
      noModelFile: "\u6ca1\u6709\u53ef\u7528\u7684\u6a21\u578b\u6587\u4ef6\u3002",
      previewingModel: "\u6b63\u5728\u9884\u89c8 {name}\u3002\u5de6\u952e\u62d6\u52a8\u65cb\u8f6c\uff0c\u53f3\u952e\u6216 Shift \u62d6\u52a8\u5e73\u79fb\uff0c\u6eda\u8f6e\u7f29\u653e\uff0c\u53cc\u51fb\u590d\u4f4d\u3002",
      previewingModelViaObj: "\u6b63\u5728\u901a\u8fc7\u914d\u5957 OBJ \u5ba1\u9605 {name}\u3002\u5de6\u952e\u62d6\u52a8\u65cb\u8f6c\uff0c\u53f3\u952e\u6216 Shift \u62d6\u52a8\u5e73\u79fb\uff0c\u6eda\u8f6e\u7f29\u653e\uff0c\u53cc\u51fb\u590d\u4f4d\u3002",
      emptyModelTag: "空网格 / 无可绘制面",
      collisionTag: "碰撞网格",
      collisionHint: "显示从已验证的烘焙数据恢复的碰撞网格。",
      collisionPreviewHint: "碰撞几何 · 网格局部坐标；运行时证据见详情，预览未应用场景变换。",
      collisionEvidence: "碰撞证据",
      collisionDecoded: "已解码存储几何",
      collisionQueryObserved: "查询中已观察到此几何 · {count} 次结果",
      collisionNotObserved: "暂无已验证的运行时观察；不代表游戏未使用",
      collisionMovement: "已唯一匹配移动查询返回结果 · {count} 次（可行走地面 {floor} 次）",
      collisionFilter: "已接受的过滤候选 · {count} 次；不代表最终移动结果",
      collisionArrays: "运行时顶点/索引数组",
      collisionArraysComplete: "完整数组与存储数据一致 · {count} 次",
      collisionArraysPrefix: "仅已捕获前缀一致 · {count} 次；未捕获尾部未知",
      collisionSurface: "有条件的表面比较 · {count} 次；位姿分别采样",
      collisionExcludedPoints: "初始重叠或非正距离扫掠 · {count} 次；未用作表面点",
      collisionSolver: "求解器接触参与尚未证明",
      collisionAuthoredOwners: "存储的预制体归属",
      collisionAuthoredHierarchy: "存储的碰撞体层级",
      collisionAuthoredFlags: "存储设置：启用 {enabled}；整个层级激活 {active}",
      collisionAuthoredYes: "是",
      collisionAuthoredNo: "否",
      collisionAuthoredBoundary: "以上为存储配置；运行时实例、激活状态和世界位置尚未证明。",
      collisionAuthoredUnavailable: "存储归属证据不可用：{reason}",
      collisionModelSources: "定义此预制体的 Model 源记录",
      collisionModelRecord: "网格 ID {grid} · Model 序号 {ordinal}",
      collisionModelPosition: "存储位置",
      collisionModelRotation: "存储旋转轴值",
      collisionModelScale: "存储缩放",
      collisionModelBoundary: "这些是定义数据；网格变换、运行时父级和最终世界位置尚未证明。预览未应用这些数值。",
      collisionModelUnavailable: "Model 源证据不可用：{reason}",
      collisionPrefabAssemblies: "存储的碰撞组合",
      collisionPrefabPreview: "预览组合",
      collisionPrefabReset: "恢复单个网格",
      collisionPrefabDownload: "下载组合 OBJ",
      collisionPrefabSummary: "已选碰撞体 {count} 个（网格 {meshes} · 盒 {boxes}）· 存储禁用 {disabled} 个 · 层级未激活 {inactive} 个 · 已选未恢复 {missing} 个",
      collisionPrefabBoundary: "组合已选 MeshCollider 及单独验证的 BoxCollider，包含存储禁用项；应用根节点及子节点的存储变换。盒形按存储中心及完整尺寸绘制。不含其他基本形状或自定义碰撞体，不表示运行时物理形状、激活或世界位置。",
      collisionBoxPart: "存储的盒形 · 大小 [{size}] · 中心 [{center}] · 触发器 {trigger}",
      collisionBoxUnavailable: "存储盒形证据不可用：{reason}",
      collisionRenderers: "同一预制体的存储渲染组件",
      collisionRendererSummary: "MeshRenderer {count} 个 · 已验证网格对象引用 {meshes} 个 · 材质槽 {slots} 个",
      collisionRendererRecord: "{hierarchy} · 材质槽 {slots} 个 · 存储启用 {enabled}",
      collisionRendererMesh: "网格引用",
      collisionRendererSlot: "材质槽 {slot}",
      collisionRendererPointer: "文件槽 {file} · PathID {path}",
      collisionRendererExact: "已验证选中目标的存储身份",
      collisionRendererUnwitnessed: "外部文件槽尚未验证",
      collisionRendererExternal: "外部 CAB 已验证，目标对象未选入",
      collisionRendererExcluded: "目标对象未选入",
      collisionRendererAmbiguous: "外部目标物理来源不唯一",
      collisionRendererNoFilter: "MeshFilter 未恢复",
      collisionRendererNull: "空引用",
      collisionRendererBoundary: "组件通过实际预制体根节点、GameObject 回链及存储层级关联。材质槽保留顺序；未恢复的资源引用明确标注。组件链接本身证明存储归属与引用，不证明运行时绘制，也不覆盖其他 Renderer 类型。",
      collisionRendererUnavailable: "存储渲染组件证据不可用：{reason}",
      collisionRenderPreview: "预览存储渲染网格",
      collisionRenderLOD: "预览存储 LOD {lod}",
      collisionRenderUngrouped: "预览未分组的存储渲染组件",
      collisionRenderDownload: "下载渲染 OBJ",
      collisionRenderMaterial: "材质存储字段 JSON",
      collisionShaderDetails: "存储 Shader 分析",
      collisionShaderUnavailable: "未找到与此材质文件匹配的 Shader 分析。",
      collisionShaderKeywords: "存储有效关键字：{keywords}",
      collisionShaderInvalid: "存储无效关键字：{keywords}",
      collisionShaderPasses: "存储 Pass：{passes}",
      collisionShaderCandidates: "条件候选 {count} / {total} 个编译程序记录（允许额外引擎关键字）",
      collisionShaderUnknown: "Shader 未声明的有效关键字：{keywords}",
      collisionShaderBoundary: "候选来自存储关键字与编译记录；运行时程序选择、Pass 执行和资源绑定尚未证明。预览仍使用中性色。",
      collisionShaderDownload: "下载 Shader 分析 JSON",
      collisionShaderParameters: "材质值与条件参数布局",
      collisionShaderStoredValues: "材质显式存储值",
      collisionShaderDefaults: "未被显式数值覆盖的 Shader 声明（{count} 个；完整字段见 JSON）",
      collisionShaderParameterPass: "{pass} · LOD {lod} · {count} 个条件程序记录",
      collisionShaderResource: "参数表资源名：{name} · 出现于 {count}/{total} 个记录",
      collisionShaderField: "{buffer}.{name} · 出现于 {count}/{total} 个记录 · 字节偏移 {offsets}",
      collisionShaderInstructions: "编译指令的静态引用（条件候选）",
      collisionShaderInstructionPass: "{pass} · LOD {lod} · {stage} · {count} 个候选程序",
      collisionShaderInstructionStatus: "寄存器关联完整 {complete}/{total}；含动态索引 {dynamic}；含匿名字节读取 {anonymous}。",
      collisionShaderInstructionResource: "{kind} · {name} · {count}/{total} 个程序引用",
      collisionShaderInstructionField: "{buffer}.{name} · {count}/{total} 个程序引用 · 字节偏移 {offsets}",
      collisionShaderInstructionBoundary: "这是保守的编译指令静态引用；已支持的指令形式按分量掩码读取，其他形式保留可能引用，不代表游戏选中或执行了该程序。动态索引和匿名偏移保留为缺口；GPU 常量、纹理视图、采样器及最终光照仍需同一绘制的运行时证据。",
      collisionTextureInspect: "在此材质槽上检查贴图",
      collisionTextureChannel: "检查贴图通道",
      collisionTextureInspectNote: "存储贴图检查：{property} · 材质槽 {slot} · UV{uv} 缩放/偏移 · {channel}。仅显示解码最高 mip；其他槽保持中性色。未应用游戏材质运算、颜色转换或运行时采样。",
      collisionRenderTextures: "存储贴图 · {count} 个非空引用",
      collisionRenderTextureUnavailable: "解码图像不可用；存储引用与字段仍保留。",
      collisionRenderTextureUV: "UV 集 {uv} · 缩放 [{scale}] · 偏移 [{offset}]",
      collisionRenderTextureInfo: "{width}×{height} · {format} · {mips} 层 mip · 存储色彩空间枚举 {space}",
      collisionRenderTextureBoundary: "贴图预览保留解码通道并按导出图像坐标上下翻转；未做色彩转换、法线重建或材质着色，不表示运行时采样结果。",
      collisionRenderBoundary: "存储的渲染几何及 LOD 成员关系，预览使用中性色。组合应用根节点和子节点的存储变换；未恢复材质外观、额外顶点流、动画、运行时 LOD 选择或世界位置。",
      collisionRenderMissing: "渲染组件 {count} 个 · 已选未恢复 {missing} 个",
      collisionRenderDirectoryMissing: "外部文件槽已验证，目标目录未选入",
      collisionRenderAbsent: "完整选中目录中无此对象",
      collisionRenderBodyUnselected: "目标身份已验证，对象内容未选入",
      collisionRenderMembership: "存储 LOD {lod} · 屏幕比例阈值 {height}",
      collisionPrefabUnavailable: "碰撞组合不可用：{reason}",
      collisionRuntimeUnavailable: "运行时证据不可用：{reason}",
      collisionBuffer: "烘焙碰撞数据 SHA-256",
      collisionIdentity: "Unity 对象标识",
      collisionTriangle: "三角形碰撞网格",
      collisionConvex: "凸碰撞包络",
      collisionUnavailable: "碰撞预览不可用：{reason}",
      emptyModelHint: "显示无可绘制面的 OBJ，保留原始标识和下载链接。",
      geometry: "几何",
      objPreviewUnavailable: "\u65e0\u6cd5\u9884\u89c8\u6b64 OBJ \u6587\u4ef6\u3002",
      fbxSummaryLoaded: "\u8fd9\u4e2a FBX \u6ca1\u6709\u53ef\u9884\u89c8\u7684\u7f51\u683c\uff0c\u4e0b\u65b9\u5c55\u793a\u6587\u4ef6\u7ed3\u6784\u6458\u8981\u3002",
      fbxSummaryUnavailable: "\u65e0\u6cd5\u8bfb\u53d6\u8fd9\u4e2a FBX \u6587\u4ef6\u7684\u7ed3\u6784\u6458\u8981\u3002",
      fbxSummaryPlaceholder: "FBX \u7ed3\u6784\u6458\u8981\u4f1a\u663e\u793a\u5728\u4e0b\u65b9\u7684\u7edf\u8ba1\u9762\u677f\u91cc\u3002",
      selectedLod: "\u5f53\u524d LOD",
      triangles: "\u4e09\u89d2\u5f62",
      vertices: "\u9876\u70b9",
      faces: "\u9762",
      objectsGroups: "\u5bf9\u8c61 / \u7ec4",
      fbxFormat: "FBX \u683c\u5f0f",
      fbxVersion: "FBX \u7248\u672c",
      fbxNodes: "\u8282\u70b9",
      fbxModels: "\u6a21\u578b\u8282\u70b9",
      fbxGeometries: "\u7f51\u683c\u8282\u70b9",
      fbxMaterials: "\u6750\u8d28\u8282\u70b9",
      fbxTextures: "\u8d34\u56fe\u8282\u70b9",
      fbxAnimations: "\u52a8\u753b\u6811",
      fbxSampleNames: "\u793a\u4f8b\u540d\u79f0",
    },
    en: {
      showFilters: "Show filters",
      hideFilters: "Hide filters",
      title: "Exported Assets",
      countLabel: "assets",
      basicFilters: "Basic filters",
      searchPlaceholder: "Search path / name / folder / group / evidence",
      type: "Type",
      category: "Category",
      source: "Source",
      sort: "Sort",
      sortPath: "Path (A-Z)",
      sortSizeDesc: "File size (high to low)",
      sortSizeAsc: "File size (low to high)",
      sortName: "File name (A-Z)",
      reset: "Reset filters",
      filterCountHint: "Counts are totals across all asset entries. Type, category and source filters must all match. OBJ files without drawable faces stay hidden until their tag is enabled.",
      noMatchingAssets: "No assets match the current search and filters. Tag counts show totals across all asset entries. Clear the search or reset filters. To include models without drawable faces, enable their tag.",
      listUnit: "items",
      empty: "Choose an exported asset from the left.",
      openRawFile: "Open raw file",
      downloadCurrentFile: "Download current file",
      copyRelativePath: "Copy relative path",
      copiedPath: "Copied path",
      copyFailed: "Copy failed",
      preview: "Preview",
      previewBackground: "Background",
      modelColor: "Model color",
      modelOnly: "Model only",
      modelLodBest: "Best per part",
      modelRecovery: "Export completeness",
      modelRecoveryGap: "{exported}/{expected} source mesh instances exported. Some referenced mesh data has not been located.",
      modelEmission: "Show emission",
      modelGameShading: "Game shading",
      modelGameShadingHelp: "Approximate character Overview and scenery lighting using name-linked material candidates. WebGL2 uses available face shadows, hair and cloth highlights. Turn off for generic preview lighting.",
      modelEmissionHelp: "Enable material emission. Bright glow can obscure surface details; turn it off to inspect the base texture and shape.",
      previewBackgroundCustom: "Custom background color",
      previewBackgroundPreset: "Background {color}",
      previewPlaceholder: "Preview will appear here.",
      inspector: "Inspector",
      relatedFiles: "Related files",
      lodVariants: "Variants",
      linkedMaterials: "Linked materials",
      linkedTextures: "Linked textures",
      referencedBy: "Referenced by",
      modelStats: "Model stats",
      images: "Images",
      models: "Models",
      videos: "Videos",
      rootFolder: "(root)",
      none: "(none)",
      unresolved: "unresolved",
      variantsCount: "{count} variants",
      copiesCount: "{count} copies",
      assetIndexError: "Unable to load asset index: {error}",
      relatedMeta: "{kind} / {size}",
      factKind: "Kind",
      factSource: "Source",
      factFolder: "Group",
      factAssetPath: "Asset path",
      factAssetPaths: "Resource paths",
      factResourceFiles: "Resource files",
      factVariantDifferences: "Variant differences",
      fbxPoseDifferences: "Includes differences in placement, pose or skin binding.",
      modelObjects: "Objects ({count})",
      animationLabel: "Animation",
      animationSearch: "Search animation clips",
      animationNone: "Rest pose",
      animationPlay: "Play",
      animationPause: "Pause",
      animationCenter: "Center",
      animationCenterTitle: "Move the view centre onto the model in its current pose",
      animationLoading: "Decoding clip…",
      animationCoverage: "{name}: {matched}/{tracks} tracks bound to this model, {frames} frames at {rate} fps",
      animationNoMatch: "{name}: no track binds to a node of this model.",
      animationUnavailable: "Animation needs serve.py and the local game install: {reason}",
      animationResults: "{count} clips",
      animationController: "Controller {name}: {states} states",
      animationControllerResults: "Controller {name}: {states} states; search {count} clips",
      animationTemplateBinding: "assigned at spawn by {templates}",
      animationTemplateUnbound: "template controller not bound: {reason}",
      animationSearchGroup: "Name search",
      animationDefaultState: "default",
      modelLod: "LOD {lod}",
      modelLodShared: "All LODs",
      modelObjectVfx: "VFX",
      modelObjectPrefabOff: "off in prefab",
      modelObjectShadow: "Shadow",
      modelObjectShadowProxy: "Shadow proxy",
      factSize: "Size",
      factCropOf: "Cropped from",
      factCopies: "Copies",
      factHash: "Hash",
      factSameHashFiles: "Same-hash files",
      factLodVariants: "Variants",
      factSelectedRawFile: "Selected raw file",
      factLodSet: "Files in group",
      factRelativePath: "Relative path",
      factImageCategory: "Image category",
      factModelTags: "Model tags",
      factTextureRole: "Texture role",
      factLod: "LOD",
      factFamily: "Family",
      factTableOwner: "Table owner",
      factPrefabOwner: "Prefab owner",
      factPreviewProxy: "Review proxy",
      categoryOther: "Other",
      textureRoleMaterial: "Material / engine texture",
      textureRoleRegular: "Regular image",
      materialJson: "{name}.json",
      openInDataPage: "Open in Data",
      relationTextureResolved: "{slots} / {name}",
      relationTextureUnresolved: "{slots} / {name} / unresolved",
      relationMaterial: "Material / {slots}",
      relationModel: "Model",
      imageRgb: "Ignore alpha / RGB",
      loadingImagePreview: "Loading image preview...",
      imagePreviewUnavailable: "Unable to preview this image.",
      rawLinkAvailable: "The raw file link is still available above.",
      imagePixels: "{width} x {height} pixels",
      loadingVideoPreview: "Loading video preview...",
      videoPreviewUnavailable: "Unable to preview this video.",
      videoDuration: "Duration {duration}",
      filePreviewUnavailable: "No in-page preview is available for this file.",
      loadingObjPreview: "Loading OBJ preview...",
      loadingFbxSummary: "Reading FBX structure...",
      noModelFile: "No model file is available.",
      previewingModel: "Previewing {name}. Drag to rotate, right-drag or Shift-drag to pan, scroll to zoom, double-click to reset.",
      previewingModelViaObj: "Reviewing {name} through a paired OBJ preview. Drag to rotate, right-drag or Shift-drag to pan, scroll to zoom, double-click to reset.",
      emptyModelTag: "Empty mesh / no drawable faces",
      collisionTag: "Collision",
      collisionHint: "Include collision meshes recovered from validated cooked data.",
      collisionPreviewHint: "Collision geometry in mesh local coordinates. Runtime evidence is in the details; no scene transform is applied to this preview.",
      collisionEvidence: "Collision evidence",
      collisionDecoded: "Decoded stored geometry",
      collisionQueryObserved: "Observed query geometry · {count} results",
      collisionNotObserved: "No validated runtime observation; this does not mean unused",
      collisionMovement: "Uniquely matched movement query returns · {count} (walkable floor: {floor})",
      collisionFilter: "Accepted filter candidates · {count}; these do not prove final movement results",
      collisionArrays: "Runtime vertex/index arrays",
      collisionArraysComplete: "Samples with complete arrays matching stored data: {count}",
      collisionArraysPrefix: "Samples with matching captured prefixes: {count}; uncaptured tails remain unknown",
      collisionSurface: "Conditional surface comparisons · {count}; poses sampled separately",
      collisionExcludedPoints: "Initial-overlap/nonpositive-distance sweeps · {count}; excluded as surface points",
      collisionSolver: "Solver-contact participation unproved",
      collisionAuthoredOwners: "Stored prefab owners",
      collisionAuthoredHierarchy: "Stored collider hierarchies",
      collisionAuthoredFlags: "Stored settings: enabled {enabled}; whole hierarchy active {active}",
      collisionAuthoredYes: "Yes",
      collisionAuthoredNo: "No",
      collisionAuthoredBoundary: "Stored configuration; live instances, activation and world placement remain unproved.",
      collisionAuthoredUnavailable: "Stored owner evidence unavailable: {reason}",
      collisionModelSources: "Model source records defining this prefab",
      collisionModelRecord: "Grid ID {grid} · Model ordinal {ordinal}",
      collisionModelPosition: "Stored position",
      collisionModelRotation: "Stored rotation axes",
      collisionModelScale: "Stored scale",
      collisionModelBoundary: "Definition data; grid transforms, runtime parents and final world placement remain unproved. The preview does not apply these values.",
      collisionModelUnavailable: "Model source evidence unavailable: {reason}",
      collisionPrefabAssemblies: "Stored collision assemblies",
      collisionPrefabPreview: "Preview assembly",
      collisionPrefabReset: "Restore single mesh",
      collisionPrefabDownload: "Download assembly OBJ",
      collisionPrefabSummary: "Selected colliders: {count} (mesh {meshes} · box {boxes}) · stored disabled: {disabled} · inactive hierarchy: {inactive} · selected unrecovered: {missing}",
      collisionPrefabBoundary: "Selected MeshColliders and separately admitted BoxColliders, including stored disabled definitions; applies root and descendant stored transforms. Boxes use stored center and full size. Other primitive/custom colliders, effective runtime shapes, activation and world placement are not reconstructed.",
      collisionBoxPart: "Stored box · size [{size}] · center [{center}] · trigger {trigger}",
      collisionBoxUnavailable: "Stored box evidence unavailable: {reason}",
      collisionRenderers: "Stored render components in the same prefab",
      collisionRendererSummary: "MeshRenderers: {count} · verified Mesh object references: {meshes} · material slots: {slots}",
      collisionRendererRecord: "{hierarchy} · material slots: {slots} · stored enabled: {enabled}",
      collisionRendererMesh: "Mesh reference",
      collisionRendererSlot: "Material slot {slot}",
      collisionRendererPointer: "File slot {file} · PathID {path}",
      collisionRendererExact: "Verified selected target identity",
      collisionRendererUnwitnessed: "External file slot unverified",
      collisionRendererExternal: "External CAB witnessed; target outside selection",
      collisionRendererExcluded: "Target outside selection",
      collisionRendererAmbiguous: "External physical target ambiguous",
      collisionRendererNoFilter: "MeshFilter unavailable",
      collisionRendererNull: "Null reference",
      collisionRendererBoundary: "Links use the actual prefab root, reciprocal GameObject components and stored hierarchy. Material slot order is retained; unresolved resources are labelled. Component links establish stored ownership and references; runtime drawing and other Renderer classes remain outside this scope.",
      collisionRendererUnavailable: "Stored render component evidence unavailable: {reason}",
      collisionRenderPreview: "Preview stored render mesh",
      collisionRenderLOD: "Preview stored LOD {lod}",
      collisionRenderUngrouped: "Preview ungrouped stored renderers",
      collisionRenderDownload: "Download render OBJ",
      collisionRenderMaterial: "Stored material fields JSON",
      collisionShaderDetails: "Stored Shader analysis",
      collisionShaderUnavailable: "No matching Shader analysis for this Material artifact.",
      collisionShaderKeywords: "Stored valid keywords: {keywords}",
      collisionShaderInvalid: "Stored invalid keywords: {keywords}",
      collisionShaderPasses: "Stored passes: {passes}",
      collisionShaderCandidates: "Conditional candidates: {count} / {total} compiled program records (additional engine keywords allowed)",
      collisionShaderUnknown: "Valid keywords undeclared by this Shader: {keywords}",
      collisionShaderBoundary: "Candidates join stored keywords to compiled records; runtime program selection, pass execution and resource binding remain unproved. The preview keeps its neutral tint.",
      collisionShaderDownload: "Download Shader analysis JSON",
      collisionShaderParameters: "Material values and conditional parameter layouts",
      collisionShaderStoredValues: "Explicit stored material values",
      collisionShaderDefaults: "Shader declarations without explicit numeric overrides ({count}; full fields in JSON)",
      collisionShaderParameterPass: "{pass} · LOD {lod} · {count} conditional program records",
      collisionShaderResource: "Parameter-table resource name: {name} · present in {count}/{total} records",
      collisionShaderField: "{buffer}.{name} · present in {count}/{total} records · byte offsets {offsets}",
      collisionShaderInstructions: "Static compiled instruction references (conditional candidates)",
      collisionShaderInstructionPass: "{pass} · LOD {lod} · {stage} · {count} candidate programs",
      collisionShaderInstructionStatus: "Complete register joins {complete}/{total}; programs with dynamic indices {dynamic}; anonymous byte reads {anonymous}.",
      collisionShaderInstructionResource: "{kind} · {name} · referenced by {count}/{total} programs",
      collisionShaderInstructionField: "{buffer}.{name} · referenced by {count}/{total} programs · byte offsets {offsets}",
      collisionShaderInstructionBoundary: "These are conservative static instruction references. Supported operand forms use component masks; other forms retain possible references. They do not prove game selection or execution. Dynamic indices and anonymous offsets remain explicit; GPU constants, texture views, samplers and final lighting require runtime evidence from the same draw.",
      collisionTextureInspect: "Inspect texture on this material slot",
      collisionTextureChannel: "Texture inspection channel",
      collisionTextureInspectNote: "Stored texture inspection: {property} · material slot {slot} · UV{uv} scale/offset · {channel}. Decoded top mip only; other slots keep a neutral tint. Game material arithmetic, colour conversion and runtime sampling are not applied.",
      collisionRenderTextures: "Stored textures · {count} non-null references",
      collisionRenderTextureUnavailable: "Decoded image unavailable; stored references and fields are retained.",
      collisionRenderTextureUV: "UV set {uv} · scale [{scale}] · offset [{offset}]",
      collisionRenderTextureInfo: "{width}×{height} · {format} · mip count {mips} · stored colour-space enum {space}",
      collisionRenderTextureBoundary: "Texture previews retain decoded channels and flip vertically for exported image coordinates; no colour conversion, normal reconstruction or material shading, and no runtime sampling claim.",
      collisionRenderBoundary: "Stored render geometry and LOD membership, previewed with a neutral tint. Assemblies apply root and descendant stored transforms; material appearance, additional vertex streams, animation, runtime LOD selection and world placement are not reconstructed.",
      collisionRenderMissing: "Renderers: {count} · selected unrecovered: {missing}",
      collisionRenderDirectoryMissing: "External slot verified; target directory outside selection",
      collisionRenderAbsent: "Target absent from complete selected directory",
      collisionRenderBodyUnselected: "Target identity verified; body outside selection",
      collisionRenderMembership: "Stored LOD {lod} · screen-relative threshold {height}",
      collisionPrefabUnavailable: "Collision assembly unavailable: {reason}",
      collisionRuntimeUnavailable: "Runtime evidence unavailable: {reason}",
      collisionBuffer: "Cooked collision SHA-256",
      collisionIdentity: "Unity object identity",
      collisionTriangle: "Triangle collision mesh",
      collisionConvex: "Convex collision hull",
      collisionUnavailable: "Collision previews unavailable: {reason}",
      emptyModelHint: "Include OBJ files with no drawable faces. These files retain their original identity and download link.",
      geometry: "Geometry",
      objPreviewUnavailable: "Unable to preview this OBJ file.",
      fbxSummaryLoaded: "This FBX has no previewable mesh, so the panel below shows its structure summary.",
      fbxSummaryUnavailable: "Unable to read a structure summary for this FBX file.",
      fbxSummaryPlaceholder: "The FBX structure summary appears in the stats panel below.",
      selectedLod: "Selected LOD",
      triangles: "Triangles",
      vertices: "Vertices",
      faces: "Faces",
      objectsGroups: "Objects / groups",
      fbxFormat: "FBX format",
      fbxVersion: "FBX version",
      fbxNodes: "Nodes",
      fbxModels: "Model nodes",
      fbxGeometries: "Geometry nodes",
      fbxMaterials: "Material nodes",
      fbxTextures: "Texture nodes",
      fbxAnimations: "Animation stacks",
      fbxSampleNames: "Sample names",
    },
  };

  const VIEWER_DEFAULTS = { rotationX: 0.35, rotationY: -2.4, zoom: 1, panX: 0, panY: 0 };
  const CHARACTER_DEFAULTS = { ...VIEWER_DEFAULTS, rotationX: 0, rotationY: 0 };
  const ASSET_STATE = {
    activeView: "story",
    uiLocale: "zh",
    loaded: false,
    loadPromise: null,
    entries: [],
    entryByRel: new Map(),
    rawEntryByRel: new Map(),
    filtered: [],
    rows: [],
    totalH: 0,
    expanded: new Set(),
    relations: {},
    // data/assets/table_owners.json: normalized asset stem -> exact exported
    // table rows whose asset-bearing field holds that stem. Absent stems are
    // unowned; nothing here is a name-prefix guess.
    tableOwners: {},
    // data/assets/prefab_owners.json: 16-hex image PathID -> bundle assets
    // whose component fields reference that exact image.
    prefabOwners: {},
    prefabOwnerStrings: [],
    exportRoot: "",
    sourceRoots: {},
    collisionStatus: null,
    selectedRel: null,
    selectedEntry: null,
    selectedVariantRel: null,
    initialAssetHandled: false,
    previewBackground: DEFAULT_PREVIEW_BACKGROUND,
    modelColor: DEFAULT_MODEL_COLOR,
    modelOnly: false,
    // Base textures expose the shape by default. Stored HDR emission can
    // saturate the LDR canvas and look like missing horns or other details.
    // Keep the authored values available through a separate display control.
    modelEmission: false,
    modelGameShading: true,
    qTimer: null,
    detailToken: 0,
    imageObjectUrl: "",
    imageIgnoreAlpha: false,
    imagePreviewRequest: 0,
    filters: createDefaultFilters(),
    facets: createAssetFacets(),
    modelCache: new Map(),
    fbxSummaryCache: new Map(),
    viewer: {
      ...VIEWER_DEFAULTS,
      dragging: false,
      dragMode: "",
      lastX: 0,
      lastY: 0,
      renderQueued: false,
      model: null,
      canvas: null,
      ctx: null,
      gl: null,
      bound: false,
    },
  };

  function stripAssetLodSuffix(value) {
    return String(value || "").replace(/(?:[_-])lod\d+$/i, "");
  }

  function exportedAssetStemInfo(rel, name) {
    const rawStem = String(name || "").replace(/\.[^.]+$/i, "");
    const split = splitPathIdExportStem(rawStem);
    if (relRequiresPathIdExportName(rel)) {
      return split ? { stem: split.base, rawStem, pathId: split.pathId } : null;
    }
    return {
      stem: split ? split.base : rawStem,
      rawStem,
      pathId: split ? split.pathId : "",
    };
  }

  function assetGroupStem(kind, stem) {
    return kind === "model" ? stripAssetLodSuffix(stem) : String(stem || "");
  }

  function stripSharedAssetPrefix(value = "") {
    const normalized = String(value || "").trim();
    const match = normalized.match(/^([A-Za-z])[_-](.+)$/);
    if (!match) return normalized;
    if (!SHARED_ASSET_NAME_PREFIXES.has(String(match[1] || "").toUpperCase())) return normalized;
    return String(match[2] || "").trim();
  }

  function inferTextureVariantStem(stem = "", ext = "") {
    if (String(ext || "").toLowerCase() !== "png") return null;
    const match = String(stem || "").match(/^(.*?)(?:[_-])([A-Za-z]{1,10})$/);
    if (!match) return null;
    const parentStem = String(match[1] || "").trim();
    const suffixLabel = String(match[2] || "").toUpperCase();
    if (!parentStem || !suffixLabel || !/^[A-Z]{1,10}$/.test(suffixLabel)) return null;

    const looksLikeTexture = /^t[_-]/i.test(stem) || /^tex(?:ture)?[_-]/i.test(stem);
    if (!KNOWN_TEXTURE_SUFFIXES.has(suffixLabel) && !looksLikeTexture) return null;

    return { parentStem, suffixLabel };
  }

  function inferGroupedFamily(entry) {
    if (!entry) return null;
    if (entry.kind === "image") return inferTextureVariantStem(entry.stem, entry.ext);

    const match = String(entry.stem || "").match(/^(.*?)(?:[_-])([^-_]+)$/);
    if (!match) return null;
    const parentStem = String(match[1] || "").trim();
    const suffixLabel = String(match[2] || "").trim();
    if (!parentStem || !suffixLabel) return null;
    // Weapon stems end in an item id (wpn_misc_0004 vs wpn_misc_0011 are
    // different weapons), not a variant of one family. Other numbered
    // chunks (HLOD clusters, water planes) still group.
    if (/^\d{4,}$/.test(suffixLabel) && /(?:^|[_-])wpn(?:[_-]|$)/i.test(parentStem)) return null;
    return { parentStem, suffixLabel };
  }

  function createDefaultFilters() {
    return { q: "", sort: "path", showEmptyModels: false, showCollision: false };
  }

  // The exported files an asset row stands for. Update badges match these
  // against the comparison feed; walking the whole row (search text, labels)
  // finds nothing more and dominated the facet render.
  function assetFilePaths(entry) {
    const own = (row) => [row.rel, row.rawRels, row.previewRel, row.cropOf];
    return [own(entry), (entry.variants || []).map(own)];
  }

  // Type/category/source chips. Counts are totals over every asset (not
  // narrowed by search); the score-ranked search stays in applyAssetFilters.
  function createAssetFacets() {
    return window.WebUI.facets.create({
      countMode: "total",
      chipClassName: "asset-filter-chip",
      groups: [
        window.WebUI.updateBadges.filterGroup("asset", (entry) => window.WebUI.updateBadges.fileStatuses(assetFilePaths(entry))),
        { id: "type", container: "#asset-type-filter", section: "asset-type", order: "count",
          values: (entry) => entry.ext || entry.kind, label: assetTypeLabel,
          title: (value) => `${assetTypeLabel(value)}\n${assetUiText("filterCountHint")}` },
        { id: "category", container: "#asset-category-filter", section: "asset-category",
          className: "asset-category-chip", values: assetCategoryValues, label: assetCategoryLabel,
          title: (value) => `${assetCategoryLabel(value)}\n${assetUiText("filterCountHint")}`,
          order: (a, b) => naturalCompare(assetCategoryLabel(a), assetCategoryLabel(b)) || naturalCompare(a, b) },
        { id: "source", container: "#asset-source-filter", section: "asset-source", order: "count",
          className: "asset-source-chip", values: (entry) => entry.source || ROOT_SOURCE,
          title: () => assetUiText("filterCountHint"),
          label: (value) => (value === ROOT_SOURCE ? assetUiText("rootFolder") : value) },
      ],
      onChange: () => applyAssetFilters(),
    });
  }

  function isMobileLayout() {
    return window.matchMedia(MOBILE_LAYOUT_QUERY).matches;
  }

  let assetPanel = null;

  function ensureAssetPanelToggle() {
    if (assetPanel) return assetPanel;
    assetPanel = window.WebUI.filters.createPanelToggle({
      panel: "#asset-filter-panel",
      toggle: "#asset-filter-toggle",
      left: "#asset-left",
      storageKey: FILTER_PANEL_STORAGE_KEY,
      isMobile: isMobileLayout,
      labels: (collapsed) => assetUiText(collapsed ? "showFilters" : "hideFilters"),
      onChange: () => renderAssetList(),
    });
    return assetPanel;
  }

  function normalizePreviewBackground(value) {
    const color = String(value || "").trim().toLowerCase();
    if (/^#[0-9a-f]{6}$/.test(color)) return color;
    if (/^#[0-9a-f]{3}$/.test(color)) {
      return `#${color[1]}${color[1]}${color[2]}${color[2]}${color[3]}${color[3]}`;
    }
    return DEFAULT_PREVIEW_BACKGROUND;
  }

  function resolveInitialPreviewBackground() {
    return normalizePreviewBackground(storageGet(PREVIEW_BG_STORAGE_KEY) || DEFAULT_PREVIEW_BACKGROUND);
  }

  function setPreviewBackground(value, { persist = true } = {}) {
    ASSET_STATE.previewBackground = normalizePreviewBackground(value);
    if (persist) storageSet(PREVIEW_BG_STORAGE_KEY, ASSET_STATE.previewBackground);
    syncPreviewBackgroundControls();
    queueModelRender();
  }

  function previewBackgroundRgb() {
    const color = normalizePreviewBackground(ASSET_STATE.previewBackground);
    return {
      r: Number.parseInt(color.slice(1, 3), 16),
      g: Number.parseInt(color.slice(3, 5), 16),
      b: Number.parseInt(color.slice(5, 7), 16),
    };
  }

  function previewBackgroundLuminance() {
    const { r, g, b } = previewBackgroundRgb();
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
  }

  function selectedAssetSupportsPreviewBackground(entry = ASSET_STATE.selectedEntry) {
    if (!entry) return false;
    const activeFile = getActiveAssetFile(entry);
    if (activeFile?.noDrawableFaces) return false;
    if (entry.kind === "image") return activeFile?.ext === "png";
    if (entry.kind !== "model") return false;
    const activeModel = getActiveModelFile(entry);
    const reviewModel = resolveReviewModelFile(activeModel);
    return ["obj", "fbx"].includes(activeModel?.ext) || reviewModel?.ext === "obj";
  }

  // Bind before mounting a second copy so both toolbars use the same markup,
  // translated labels and disabled states without sharing model preferences.
  function bindPreviewControls(root, options, changed) {
    const field = (name) => root.querySelector(`#asset-${name}`);
    const background = field("preview-bg-color");
    const presets = field("preview-bg-presets");
    const color = field("model-color");
    const colorLabel = field("model-color-label");
    const toggles = [
      ["only", "modelOnly"],
      ["emission", "modelEmission"],
      ["shading", "modelGameShading"],
    ].map(([name, key]) => ({
      key, input: field(`model-${name}`), label: field(`model-${name}-label`), text: field(`model-${name}-text`),
    }));
    const sync = (isModel = true) => {
      const bg = ASSET_STATE.previewBackground;
      if (background.value !== bg) background.value = bg;
      for (const button of presets.querySelectorAll(".asset-preview-bg-swatch")) {
        const swatch = button.dataset.color;
        button.classList.toggle("is-active", swatch === bg);
        button.setAttribute("aria-pressed", String(swatch === bg));
        button.title = assetUiText("previewBackgroundPreset", { color: swatch });
        button.setAttribute("aria-label", button.title);
      }
      color.hidden = colorLabel.hidden = !isModel;
      if (color.value !== options.modelColor) color.value = options.modelColor;
      colorLabel.textContent = assetUiText("modelColor");
      color.setAttribute("aria-label", colorLabel.textContent);
      for (const { key, input, label, text } of toggles) {
        label.hidden = !isModel;
        text.textContent = assetUiText(key);
        if (key !== "modelOnly") label.title = assetUiText(`${key}Help`);
        input.checked = options[key];
        input.disabled = key !== "modelOnly" && options.modelOnly;
      }
    };
    const changeBackground = (value) => {
      setPreviewBackground(value);
      if (options !== ASSET_STATE) {
        sync();
        changed("previewBackground");
      }
    };
    background.addEventListener("input", () => changeBackground(background.value));
    presets.addEventListener("click", (ev) => {
      const button = ev.target.closest(".asset-preview-bg-swatch");
      if (button) changeBackground(button.dataset.color);
    });
    color.addEventListener("input", () => {
      options.modelColor = normalizePreviewBackground(color.value);
      changed("modelColor");
    });
    for (const { key, input } of toggles) {
      input.addEventListener("change", () => {
        options[key] = input.checked;
        sync();
        changed(key);
      });
    }
    return sync;
  }

  let syncAssetControls;
  function syncPreviewBackgroundControls(entry = ASSET_STATE.selectedEntry) {
    const controls = $("#asset-preview-bg-controls");
    const stage = $("#asset-preview-stage");
    if (!controls || !stage) return;
    const enabled = selectedAssetSupportsPreviewBackground(entry);
    controls.hidden = !enabled;
    $("#asset-image-rgb-label").hidden = entry?.kind !== "image";
    $("#asset-image-rgb-text").textContent = assetUiText("imageRgb");
    $("#asset-image-rgb").checked = ASSET_STATE.imageIgnoreAlpha;
    syncAssetControls(entry?.kind === "model");
    stage.classList.toggle("has-preview-bg", enabled);
    stage.style.setProperty("--asset-preview-bg-color", ASSET_STATE.previewBackground);
  }

  function resolveInitialUiLocale() {
    const fromWindow = normalizeUiLocale(window.WEBUI_UI_LOCALE);
    if (fromWindow) return fromWindow;
    const stored = normalizeUiLocale(storageGet(UI_LOCALE_STORAGE_KEY));
    if (stored) return stored;
    return document.documentElement.lang.toLowerCase().startsWith("zh") ? "zh" : "en";
  }

  function assetUiText(key, replacements = {}) {
    const locale = ASSET_UI_TEXTS[ASSET_STATE.uiLocale] || ASSET_UI_TEXTS.en;
    const template = locale[key] || ASSET_UI_TEXTS.en[key] || key;
    return applyTemplate(template, replacements);
  }

  function assetKindLabel(kind) {
    if (kind === "image") return assetUiText("images");
    if (kind === "model") return assetUiText("models");
    if (kind === "video") return assetUiText("videos");
    return assetTypeLabel(kind);
  }

  function assetBadgeClass(kind) {
    if (kind === "image") return "asset-badge-image";
    if (kind === "model") return "asset-badge-model";
    if (kind === "video") return "asset-badge-video";
    return "asset-badge-file";
  }

  function supportsAssetVariants(kind) {
    return kind === "image" || kind === "model";
  }

  function assetTypeLabel(type) {
    return String(type || "").toUpperCase() || assetUiText("none");
  }

  function applyAssetUiStrings() {
    $("#asset-app-title").textContent = assetUiText("title");
    $("#asset-count-label").textContent = assetUiText("countLabel");
    $("#asset-basic-filter-label").textContent = assetUiText("basicFilters");
    if (assetPanel) assetPanel.sync();
    $("#asset-q").placeholder = assetUiText("searchPlaceholder");
    $("#asset-type-label").textContent = assetUiText("type");
    $("#asset-category-label").textContent = assetUiText("category");
    $("#asset-source-label").textContent = assetUiText("source");
    $("#asset-sort-label").textContent = assetUiText("sort");
    $("#asset-sort-path").textContent = assetUiText("sortPath");
    $("#asset-sort-size-desc").textContent = assetUiText("sortSizeDesc");
    $("#asset-sort-size-asc").textContent = assetUiText("sortSizeAsc");
    $("#asset-sort-name").textContent = assetUiText("sortName");
    $("#asset-reset").textContent = assetUiText("reset");
    $("#asset-list-meta-label").textContent = assetUiText("listUnit");
    if (!ASSET_STATE.selectedEntry) $("#asset-empty").textContent = assetUiText("empty");
    $("#asset-open-raw").textContent = assetUiText("openRawFile");
    $("#asset-download-current").textContent = assetUiText("downloadCurrentFile");
    $("#asset-copy-path").textContent = assetUiText("copyRelativePath");
    $("#asset-preview-label").textContent = assetUiText("preview");
    $("#asset-preview-bg-label").textContent = assetUiText("previewBackground");
    $("#asset-preview-bg-color").title = assetUiText("previewBackgroundCustom");
    $("#asset-preview-bg-color").setAttribute("aria-label", assetUiText("previewBackgroundCustom"));
    syncPreviewBackgroundControls();
    $("#asset-preview-placeholder").textContent = assetUiText("previewPlaceholder");
    $("#asset-inspector-label").textContent = assetUiText("inspector");
    $("#asset-related-label").textContent = assetUiText("relatedFiles");
    $("#asset-variants-label").textContent = assetUiText("lodVariants");
    $("#asset-materials-label").textContent = assetUiText("linkedMaterials");
    $("#asset-textures-label").textContent = assetUiText("linkedTextures");
    $("#asset-references-label").textContent = assetUiText("referencedBy");
    $("#asset-model-stats-label").textContent = assetUiText("modelStats");
  }

  function setAssetUiLocale(locale, { refresh = true } = {}) {
    ASSET_STATE.uiLocale = normalizeUiLocale(locale) || "en";
    applyAssetUiStrings();
    setDocumentTitleForView(ASSET_STATE.activeView);

    if (!refresh || !ASSET_STATE.loaded) return;
    window.WebUI.updateBadges.syncFilter("asset", "files", ASSET_STATE.facets);
    ASSET_STATE.facets.render();
    applyAssetFilters();
    if (ASSET_STATE.selectedEntry) renderSelectedAsset();
  }

  function resolveViewFromHash() {
    const hash = (window.location.hash || "").replace(/^#/, "").toLowerCase();
    if (hash === "activities") return "activities"; // Legacy links normalize in setActiveView.
    return AVAILABLE_VIEWS.has(hash) ? hash : "story";
  }

  function debugViewsEnabled() {
    return document.body.classList.contains("show-debug");
  }

  function availableView(view) {
    const candidate = AVAILABLE_VIEWS.has(view) ? view : "story";
    if (!DEBUG_ONLY_VIEWS.has(candidate) || debugViewsEnabled()) return candidate;
    return DEBUG_VIEW_FALLBACKS[candidate] || "story";
  }

  function syncDebugViewVisibility() {
    const enabled = debugViewsEnabled();
    $$(".view-tab[data-debug-view]").forEach((button) => {
      button.hidden = !enabled;
    });
    if (!enabled && DEBUG_ONLY_VIEWS.has(ASSET_STATE.activeView)) {
      setActiveView(DEBUG_VIEW_FALLBACKS[ASSET_STATE.activeView] || "story");
    }
  }

  function updateHashForView(view) {
    const nextHash = AVAILABLE_VIEWS.has(view) ? `#${view}` : "#story";
    if (window.location.hash === nextHash) return;
    const url = `${window.location.pathname}${window.location.search}${nextHash}`;
    history.replaceState(null, "", url);
  }

  function setViewBusy(view, busy) {
    const page = document.querySelector(`.page-view[data-view="${view}"]`);
    if (!page) return;
    page.setAttribute("aria-busy", busy ? "true" : "false");
  }

  function setShellStatus(message = "", { tone = "info", view = ASSET_STATE.activeView } = {}) {
    const status = $("#shell-status");
    if (!status) return;
    const text = String(message || "").trim();
    status.textContent = text;
    status.dataset.tone = tone;
    status.dataset.view = view || "";
    status.hidden = !text || (view && view !== ASSET_STATE.activeView);
  }

  function clearShellStatus(view = "") {
    const status = $("#shell-status");
    if (!status || (view && status.dataset.view !== view)) return;
    status.textContent = "";
    status.hidden = true;
    delete status.dataset.tone;
    delete status.dataset.view;
  }

  function setDocumentTitleForView(view) {
    const titleKeys = {
      story: "storyPageTitle",
      characters: "charactersPageTitle",
      gameplay: "gameplayPageTitle",
      audio: "audioPageTitle",
      "map": "mapRecoveryPageTitle",
      assets: "assetsPageTitle",
      reference: "referencePageTitle",
      updates: "updatesPageTitle",
      recovery: "recoveryPageTitle",
      "data-inspector": "dataInspectorPageTitle",
    };
    const pageTitle = uiText(titleKeys[view] || titleKeys.story);
    document.title = `${pageTitle} \u00b7 ${uiText("siteTitle")}`;
  }

  function setActiveView(view, { updateHash = true } = {}) {
    if (view === "activities") {
      const url = new URL(location.href);
      url.hash = "gameplay";
      url.searchParams.set("gameplayKind", "activity");
      url.searchParams.delete("activityTable");
      history.replaceState(history.state, "", url);
      view = "gameplay";
    }
    const requestedView = AVAILABLE_VIEWS.has(view) ? view : "story";
    ASSET_STATE.activeView = availableView(requestedView);
    document.body.dataset.activeView = ASSET_STATE.activeView;

    $$(".view-tab").forEach((button) => {
      const isActive = button.dataset.view === ASSET_STATE.activeView;
      button.classList.toggle("is-active", isActive);
      button.setAttribute("aria-selected", isActive ? "true" : "false");
      button.tabIndex = isActive ? 0 : -1;
      if (isActive) button.scrollIntoView({ block: "nearest", inline: "nearest" });
    });
    $$(".page-view").forEach((page) => {
      const isActive = page.dataset.view === ASSET_STATE.activeView;
      page.hidden = !isActive;
      page.classList.toggle("is-active", isActive);
    });

    const shellStatus = $("#shell-status");
    if (shellStatus) shellStatus.hidden = !shellStatus.textContent || shellStatus.dataset.view !== ASSET_STATE.activeView;

    if (updateHash || ASSET_STATE.activeView !== requestedView) {
      updateHashForView(ASSET_STATE.activeView);
    }
    setDocumentTitleForView(ASSET_STATE.activeView);

    if (ASSET_STATE.activeView === "assets") {
      ensureAssetsLoaded().then(() => {
        renderAssetList();
        if (ASSET_STATE.selectedEntry) renderSelectedAsset();
        queueModelRender();
      }).catch(() => {});
    }

    window.dispatchEvent(new CustomEvent("webui:view-changed", {
      detail: { view: ASSET_STATE.activeView },
    }));

    requestAnimationFrame(() => {
      window.dispatchEvent(new Event("resize"));
    });
  }

  function bindViewTabs() {
    const tabs = $$(".view-tab");
    const openTab = (view) => {
      if (view === "gameplay" && window.WebUI.gameplayTabs) {
        window.WebUI.gameplayTabs.open("character", "", { fresh: true });
      } else {
        const url = new URL(location.href);
        url.search = "";
        url.hash = "";
        history.replaceState(history.state, "", url);
        setActiveView(view);
      }
    };
    tabs.forEach((button) => {
      button.addEventListener("click", () => openTab(button.dataset.view));
    });
    $("#view-tabs")?.addEventListener("keydown", (event) => {
      if (!event.target.matches(".view-tab")) return;
      const visibleTabs = tabs.filter((tab) => !tab.hidden);
      const currentIndex = visibleTabs.indexOf(event.target);
      if (currentIndex < 0) return;
      let nextIndex = currentIndex;
      if (event.key === "ArrowRight") nextIndex = (currentIndex + 1) % visibleTabs.length;
      else if (event.key === "ArrowLeft") nextIndex = (currentIndex - 1 + visibleTabs.length) % visibleTabs.length;
      else if (event.key === "Home") nextIndex = 0;
      else if (event.key === "End") nextIndex = visibleTabs.length - 1;
      else return;
      event.preventDefault();
      const nextTab = visibleTabs[nextIndex];
      nextTab.focus();
      openTab(nextTab.dataset.view);
    });
    window.addEventListener("hashchange", () => {
      // Normalize retired/unknown hashes as well as selecting valid views.
      setActiveView(resolveViewFromHash(), { updateHash: false });
    });
  }

  function bindAssetEvents() {
    $("#asset-q").addEventListener("input", (ev) => {
      clearTimeout(ASSET_STATE.qTimer);
      const value = ev.target.value;
      ASSET_STATE.qTimer = setTimeout(() => {
        ASSET_STATE.filters.q = value.trim().toLowerCase();
        applyAssetFilters();
      }, 120);
    });

    $("#asset-sort").addEventListener("change", (ev) => {
      ASSET_STATE.filters.sort = ev.target.value;
      applyAssetFilters();
    });

    $("#asset-reset").addEventListener("click", () => {
      ASSET_STATE.filters = createDefaultFilters();
      $("#asset-q").value = "";
      $("#asset-sort").value = "path";
      ASSET_STATE.facets.reset();
    });

    $("#asset-image-rgb").addEventListener("change", (ev) => {
      ASSET_STATE.imageIgnoreAlpha = ev.target.checked;
      const entry = ASSET_STATE.selectedEntry;
      if (entry?.kind === "image") renderImagePreview(getActiveAssetFile(entry) || entry);
    });
    $("#asset-list-wrap").addEventListener("scroll", renderAssetList);
    window.addEventListener("resize", () => {
      renderAssetList();
      queueModelRender();
    });

    $("#asset-list").addEventListener("click", (ev) => {
      const groupRow = ev.target.closest(".asset-group-row");
      if (groupRow) {
        toggleAssetPath(groupRow.dataset.path || "");
        return;
      }

      const itemRow = ev.target.closest(".asset-item-row");
      if (!itemRow) return;
      const entry = ASSET_STATE.entryByRel.get(itemRow.dataset.rel || "");
      if (entry) selectAsset(entry, { scrollIntoView: false });
    });

    $("#asset-copy-path").addEventListener("click", async () => {
      const rel = getSelectedAssetRelForUrl();
      if (!rel) return;
      const ok = await copyTextToClipboard(rel);
      $("#asset-copy-path").textContent = ok ? assetUiText("copiedPath") : assetUiText("copyFailed");
      window.setTimeout(() => {
        $("#asset-copy-path").textContent = assetUiText("copyRelativePath");
      }, 1200);
    });
  }

  function ensureAssetsLoaded() {
    if (ASSET_STATE.loaded) return Promise.resolve();
    if (ASSET_STATE.loadPromise) return ASSET_STATE.loadPromise;

    setViewBusy("assets", true);
    clearShellStatus("assets");
    window.WebUI.showLoader("assets");
    ASSET_STATE.loadPromise = window.WebUI.fetchWithProgress("data/assets/index.json", {
        onProgress: window.WebUI.loaderProgress("assets"),
      })
        .then((res) => {
          if (!res.ok) throw new Error(`assets/index.json HTTP ${res.status}`);
          return res.json();
        })
      .then(async (payload) => {
        window.WebUI.updateLoaderPhase("assets", "preparing");
        await window.WebUI.nextPaint();
        await window.WebUI.updateBadges.loadFiles();

        const hydrated = hydrateEntries(payload.entries || []);
        ASSET_STATE.entries = hydrated.entries;
        ASSET_STATE.entryByRel = hydrated.entryByRel;
        ASSET_STATE.rawEntryByRel = hydrated.rawEntryByRel;
        // Optional sidecar: a missing or stale file leaves every asset
        // unowned instead of failing the page.
        fetch("data/assets/table_owners.json")
          .then((res) => (res.ok ? res.json() : null))
          .then((owners) => {
            ASSET_STATE.tableOwners = (owners && owners.entries) || {};
            if (ASSET_STATE.selectedEntry) renderSelectedAsset();
          })
          .catch(() => {});
        fetch("data/assets/prefab_owners.json")
          .then((res) => (res.ok ? res.json() : null))
          .then((owners) => {
            ASSET_STATE.prefabOwners = (owners && owners.entries) || {};
            ASSET_STATE.prefabOwnerStrings = (owners && owners.strings) || [];
            if (ASSET_STATE.selectedEntry) renderSelectedAsset();
          })
          .catch(() => {});
        ASSET_STATE.exportRoot = String(payload.root || "").replace(/\\/g, "/").replace(/^\/+|\/+$/g, "");
        ASSET_STATE.collisionStatus = payload.collision || null;
        ASSET_STATE.sourceRoots = payload.sourceRoots && typeof payload.sourceRoots === "object"
          ? Object.fromEntries(
              Object.entries(payload.sourceRoots).map(([key, value]) => [
                key,
                String(value || "").replace(/\\/g, "/").replace(/^\/+|\/+$/g, ""),
              ])
            )
          : {};
        ASSET_STATE.loaded = true;
        $("#asset-count").textContent = ASSET_STATE.entries.length.toLocaleString();
        window.WebUI.updateLoaderPhase("assets", "rendering");
        await window.WebUI.nextPaint();

        window.WebUI.updateBadges.syncFilter("asset", "files", ASSET_STATE.facets);
        ASSET_STATE.facets.render(ASSET_STATE.entries);
        seedAssetExpansions();
        applyAssetFilters();
        applyInitialAssetSelection();
        await window.WebUI.nextPaint();
        window.WebUI.hideLoader("assets");
        setViewBusy("assets", false);
        $("#asset-empty")?.classList.remove("is-error");
      })
      .catch((error) => {
        window.WebUI.hideLoader("assets");
        setViewBusy("assets", false);
        ASSET_STATE.loadPromise = null;
        $("#asset-empty").textContent = assetUiText("assetIndexError", { error: String(error) });
        $("#asset-empty").classList.add("is-error");
        setShellStatus(assetUiText("assetIndexError", { error: String(error) }), { tone: "error", view: "assets" });
        throw error;
      });

    return ASSET_STATE.loadPromise;
  }

  // Assets and Updates can open a model first. Keep the same lazy sidecar
  // across both views, including when the Assets list loads afterwards.
  function ensureAssetRelations() {
    if (!ASSET_STATE.relationsPromise) {
      ASSET_STATE.relationsPromise = fetch("data/assets/relations.json")
        .then((res) => (res.ok ? res.json() : null))
        .catch(() => null)
        .then((payload) => {
          ASSET_STATE.relations = (payload && payload.relations) || {};
          ASSET_STATE.relationsLoaded = true;
        });
    }
    return ASSET_STATE.relationsPromise;
  }

  let storedShaderPromise;
  function validStoredShaderInstructions(value) {
    const count = (v) => Number.isSafeInteger(v) && v >= 0;
    return value && Array.isArray(value.passes) && value.passes.every((p) =>
      typeof p.passName === "string" && ["vertex","fragment"].includes(p.stage) && count(p.shaderLOD) &&
      count(p.candidatePrograms) && [p.completeRegisterJoins,p.dynamicReadPrograms,p.anonymousReadPrograms].every((v) => count(v) && v <= p.candidatePrograms) &&
      Array.isArray(p.namedResourceReads) && p.namedResourceReads.every((r) => typeof r.name === "string" && ["t","s","u"].includes(r.kind) && count(r.presentPrograms) && r.presentPrograms <= p.candidatePrograms) &&
      Array.isArray(p.namedFieldReads) && p.namedFieldReads.every((f) => typeof f.name === "string" && typeof f.buffer === "string" &&
        count(f.presentPrograms) && f.presentPrograms <= p.candidatePrograms && Array.isArray(f.byteOffsets) && f.byteOffsets.every(count)) &&
      Array.isArray(p.gaps) && p.gaps.every((g) => typeof g.register === "string" && typeof g.reason === "string" && count(g.presentPrograms) && g.presentPrograms <= p.candidatePrograms));
  }
  function storedShaderDetails(asset) {
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = assetUiText("collisionShaderDetails");
    const body = document.createElement("div");
    details.append(summary, body);
    details.addEventListener("toggle", async () => {
      if (!details.open || details.dataset.loaded) return;
      details.dataset.loaded = "1";
      storedShaderPromise ||= fetch("data/assets/shader_analysis/index.json")
        .then((r) => r.ok ? r.json() : null).catch(() => null);
      const payload = await storedShaderPromise;
      const info = payload?.schema === "endfield.assets-shader-analysis.v3" && payload.status === "validated"
        ? payload.bindings?.[asset.rel] : null;
      const keywordArrays = [info?.validKeywords, info?.invalidKeywords, info?.passNames, info?.undeclaredValidKeywords];
      if (!info || info.schema !== "endfield.stored-material-shader-info.v3" || typeof asset.sha256 !== "string" || !asset.sha256 ||
          info.materialArtifactSha256 !== asset.sha256 || typeof info.name !== "string" ||
          !keywordArrays.every((a) => Array.isArray(a) && a.every((v) => typeof v === "string")) ||
          !Number.isSafeInteger(info.conditionalCandidateCount) || !Number.isSafeInteger(info.compiledVariantCount) ||
          info.conditionalCandidateCount < 0 || info.compiledVariantCount < info.conditionalCandidateCount ||
          (info.instructions !== undefined && !validStoredShaderInstructions(info.instructions))) {
        body.textContent = assetUiText("collisionShaderUnavailable");
        return;
      }
      body.textContent = [info.name,
        assetUiText("collisionShaderKeywords", {keywords:info.validKeywords.join(", ") || "—"}),
        assetUiText("collisionShaderInvalid", {keywords:info.invalidKeywords.join(", ") || "—"}),
        assetUiText("collisionShaderPasses", {passes:info.passNames.join(", ") || "—"}),
        assetUiText("collisionShaderCandidates", {count:info.conditionalCandidateCount,total:info.compiledVariantCount}),
        ...(info.undeclaredValidKeywords.length ? [assetUiText("collisionShaderUnknown", {keywords:info.undeclaredValidKeywords.join(", ")})] : []),
        assetUiText("collisionShaderBoundary")].join("\n");
      if (typeof info.shaderAnalysisUrl === "string" && info.shaderAnalysisUrl.startsWith("/data/assets/shader_analysis/selection-")) {
        const link = document.createElement("a");
        link.href = info.shaderAnalysisUrl; link.download = info.shaderAnalysisUrl.split("/").pop();
        link.textContent = assetUiText("collisionShaderDownload");
        body.append(document.createTextNode("\n"), link);
      }
      if (info.parameters) {
        const parameters = document.createElement("details"), title = document.createElement("summary");
        title.textContent = assetUiText("collisionShaderParameters"); parameters.appendChild(title);
        const values = document.createElement("details"), valuesTitle = document.createElement("summary"), valueRows = document.createElement("div");
        valuesTitle.textContent = assetUiText("collisionShaderStoredValues") + ` (${info.parameters.storedValues.length})`;
        valueRows.textContent = info.parameters.storedValues.map((v) => v.name + " = " + JSON.stringify(v.value)).join("\n");
        values.append(valuesTitle,valueRows); parameters.append(values,document.createTextNode(assetUiText("collisionShaderDefaults", {count:info.parameters.unoverriddenDeclarations.length})));
        for (const pass of info.parameters.passes) {
          const section = document.createElement("details"), heading = document.createElement("summary");
          heading.textContent = assetUiText("collisionShaderParameterPass", {pass:pass.passName,lod:pass.shaderLOD,count:pass.candidateRecords});
          const fields = document.createElement("div");
          fields.textContent = [...pass.namedResources.map((r) => assetUiText("collisionShaderResource", {name:r.name,count:r.presentRecords,total:pass.candidateRecords})),
            ...pass.namedFields.map((f) => assetUiText("collisionShaderField", {buffer:f.buffer,name:f.name,count:f.presentRecords,total:pass.candidateRecords,
              offsets:[...new Set(f.alternatives.map((a) => a.byteOffset))].join(", ")}))].join("\n");
          section.append(heading, fields); parameters.appendChild(section);
        }
        parameters.appendChild(document.createTextNode(assetUiText("collisionShaderBoundary"))); body.appendChild(parameters);
      }
      if (info.instructions?.passes.length) {
        const instructions = document.createElement("details"), title = document.createElement("summary");
        title.textContent = assetUiText("collisionShaderInstructions"); instructions.append(title);
        for (const pass of info.instructions.passes) {
          const section = document.createElement("details"), heading = document.createElement("summary"), reads = document.createElement("div");
          heading.textContent = assetUiText("collisionShaderInstructionPass", {pass:pass.passName,lod:pass.shaderLOD,stage:pass.stage,count:pass.candidatePrograms});
          reads.textContent = [assetUiText("collisionShaderInstructionStatus", {complete:pass.completeRegisterJoins,total:pass.candidatePrograms,dynamic:pass.dynamicReadPrograms,anonymous:pass.anonymousReadPrograms}),
            ...pass.namedResourceReads.map((r) => assetUiText("collisionShaderInstructionResource", {kind:r.kind,name:r.name,count:r.presentPrograms,total:pass.candidatePrograms})),
            ...pass.namedFieldReads.map((f) => assetUiText("collisionShaderInstructionField", {buffer:f.buffer,name:f.name,count:f.presentPrograms,total:pass.candidatePrograms,offsets:f.byteOffsets.join(", ")})),
            ...pass.gaps.map((g) => `${g.register}: ${g.reason} (${g.presentPrograms}/${pass.candidatePrograms})`)].join("\n");
          section.append(heading,reads); instructions.append(section);
        }
        instructions.append(document.createTextNode(assetUiText("collisionShaderInstructionBoundary"))); body.append(instructions);
      }
    });
    return details;
  }

  function normalizeImageCategory(value) {
    const category = String(value || "").trim().toLowerCase();
    return category || "other";
  }

  function assetCategoryLabel(category) {
    const value = normalizeImageCategory(category);
    if (value === "other") return assetUiText("categoryOther");
    if (value === "material-like") return assetUiText("textureRoleMaterial");
    const prefixMatch = value.match(/^model-prefix-([a-z])$/);
    if (prefixMatch) return `Model Prefix ${prefixMatch[1].toUpperCase()}`;
    if (MODEL_CATEGORY_LABELS[value]) return MODEL_CATEGORY_LABELS[value];
    return value
      .replace(/[_-]/g, " ")
      .replace(/\b[a-z]/g, (char) => char.toUpperCase());
  }

  function isObjModel(kind, ext) {
    return kind === "model" && String(ext || "").toLowerCase() === "obj";
  }

  function modelBaseStem(stem = "") {
    return assetGroupStem("model", stem).trim();
  }

  function modelPrefixMatch(stem = "") {
    return modelBaseStem(stem).match(MODEL_PREFIX_RE);
  }

  function modelStemWithoutPrefix(stem = "") {
    const base = modelBaseStem(stem);
    const match = base.match(MODEL_PREFIX_RE);
    return match ? String(match[2] || "").trim() : base;
  }

  function isUnpatternedObjStem(stem = "") {
    const base = modelBaseStem(stem);
    return !base || /^\d+$/.test(base) || !MODEL_PREFIX_RE.test(base);
  }

  function deriveModelGroupInfo(kind = "", stem = "", ext = "") {
    if (!isObjModel(kind, ext)) return null;
    if (isUnpatternedObjStem(stem)) return { ...MODEL_UNPATTERNED_OBJ_GROUP };
    const groupStem = modelStemWithoutPrefix(stem);
    if (!groupStem) return { ...MODEL_UNPATTERNED_OBJ_GROUP };
    const originalStem = modelBaseStem(stem);
    return {
      key: groupStem.toLowerCase(),
      label: groupStem,
      raw: originalStem && originalStem !== groupStem ? originalStem : "",
    };
  }

  function classifyModelSemanticCategory(stem = "") {
    const normalized = modelStemWithoutPrefix(stem).toLowerCase();
    const tokens = new Set(normalized.split(/[^a-z0-9]+/).filter(Boolean));
    for (const rule of MODEL_SEMANTIC_CATEGORY_RULES) {
      if (rule.tokens.some((token) => tokens.has(token))) return rule.category;
    }
    return "";
  }

  function deriveModelCategories(kind = "", stem = "", ext = "") {
    if (!isObjModel(kind, ext)) return [];
    const categories = [];
    const match = modelPrefixMatch(stem);
    categories.push(match && !isUnpatternedObjStem(stem) ? `model-prefix-${match[1].toLowerCase()}` : "model-unpatterned-obj");
    const semantic = classifyModelSemanticCategory(stem);
    if (semantic && !categories.includes(semantic)) categories.push(semantic);
    return categories;
  }

  function chooseModelCategories(entries) {
    const counts = {};
    for (const entry of entries || []) {
      for (const category of entry?.modelCategories || []) {
        counts[category] = (counts[category] || 0) + 1;
      }
    }
    const categories = Object.keys(counts);
    categories.sort((a, b) => {
      const aPrefix = a.startsWith("model-prefix-") || a === "model-unpatterned-obj";
      const bPrefix = b.startsWith("model-prefix-") || b === "model-unpatterned-obj";
      if (aPrefix !== bPrefix) return aPrefix ? -1 : 1;
      return (counts[b] - counts[a]) || naturalCompare(a, b);
    });
    return categories;
  }

  function chooseImageCategory(entries) {
    const counts = countBy(entries || [], (entry) => normalizeImageCategory(entry && entry.imageCategory));
    const categories = Object.keys(counts);
    if (!categories.length) return "other";
    categories.sort((a, b) => {
      if (a === "other" && b !== "other") return 1;
      if (b === "other" && a !== "other") return -1;
      return (counts[b] - counts[a]) || naturalCompare(a, b);
    });
    return categories[0] || "other";
  }

  function isCharacterIllustrationImage(entry) {
    if (!entry || normalizeImageCategory(entry.imageCategory) !== "character") return false;
    return /^pic(?:[_-][a-z0-9]+)*[_-]chr(?:[_-]|$)/i.test(entry.stem || entry.rawStem || "");
  }

  function deriveImageExtraCategories(entry) {
    const categories = [];
    if (isCharacterIllustrationImage(entry)) categories.push("character-illustration");
    return categories;
  }

  function chooseImageExtraCategories(entries) {
    const values = new Set();
    for (const entry of entries || []) {
      for (const category of entry?.imageExtraCategories || deriveImageExtraCategories(entry)) {
        const normalized = normalizeImageCategory(category);
        if (normalized && normalized !== "other") values.add(normalized);
      }
    }
    return Array.from(values).sort((a, b) => naturalCompare(assetCategoryLabel(a), assetCategoryLabel(b)) || naturalCompare(a, b));
  }

  function assetCategoryValues(entry) {
    if (!entry) return [];
    if (entry.kind === "image") {
      const values = new Set([normalizeImageCategory(entry.imageCategory)]);
      for (const category of entry.imageExtraCategories || []) {
        const normalized = normalizeImageCategory(category);
        if (normalized && normalized !== "other") values.add(normalized);
      }
      if (entry.materialLike) values.add("material-like");
      return Array.from(values);
    }
    if (entry.kind === "model") {
      return Array.isArray(entry.modelCategories) ? entry.modelCategories.filter(Boolean) : [];
    }
    return [];
  }

  function formatAssetCategoryMeta(entry) {
    const values = assetCategoryValues(entry).map(assetCategoryLabel);
    if (entry.noDrawableFaces) values.push(assetUiText("emptyModelTag"));
    if (entry.collision) values.push(assetUiText("collisionTag"));
    return values.join(" / ");
  }

  function modelRecoveryForRaw(raw) {
    const recovery = raw.mr;
    return recovery?.status === "incomplete_geometry" && recovery.h && recovery.h === raw.h
      && Number.isSafeInteger(recovery.expected) && Number.isSafeInteger(recovery.exported)
      && recovery.exported >= 0 && recovery.expected > recovery.exported ? recovery : null;
  }

  function hydrateEntries(entries) {
    const hydrated = entries.map((raw) => {
      // Unity object documents are browsed on the Data page; an index built
      // before they left this page may still list them, so unknown kinds drop.
      const kind = String(raw.k || "image");
      if (!["image", "model", "video"].includes(kind)) return null;
      const rel = String(raw.r || "");
      const parts = rel.split("/").filter(Boolean);
      const name = parts[parts.length - 1] || rel;
      const source = parts[0] || "";
      const dirParts = parts.slice(1, -1);
      const dir = dirParts.join("/");
      const extIndex = name.lastIndexOf(".");
      const ext = extIndex >= 0 ? name.slice(extIndex + 1).toLowerCase() : "";
      const stemInfo = exportedAssetStemInfo(rel, name);
      if (!stemInfo || !stemInfo.stem) return null;
      const stem = raw.cl && raw.n ? String(raw.n) : stemInfo.stem;
      const groupInfo = deriveAssetGroupInfo(kind, stem, ext);
      const textureVariant = kind === "image" ? inferTextureVariantStem(stem, ext) : null;
      // Animator FBX: the prefab path recovered from the asset map. Same-name
      // prefabs at different paths can differ, so LOD families stay scoped to
      // their prefab path. Identical exported content is collapsed below.
      const container = kind === "model" ? String(raw.c || "") : "";
      const resourcePaths = kind === "model"
        ? Array.from(new Set([container, ...(raw.cs || [])].filter(Boolean)))
        : [];
      const variantScope = raw.cl ? `${source}::${raw.cl.key}` : ext === "fbx" ? `${source}::${container || rel}` : (kind === "model" || textureVariant ? source : dir);
      const lodMatch = kind === "model" ? stem.match(/(?:^|[_-])lod(\d+)$/i) : null;
      const lod = lodMatch ? Number(lodMatch[1]) : null;
      const imageCategory = kind === "image" ? normalizeImageCategory(raw.ic) : "";
      const imageExtraCategories = kind === "image" ? deriveImageExtraCategories({ imageCategory, stem, rawStem: stemInfo.rawStem }) : [];
      const materialLike = kind === "image" && !!raw.mt;
      const modelCategories = kind === "model" ? deriveModelCategories(kind, stem, ext) : [];
      return {
        kind,
        rel,
        size: Number(raw.s || 0),
        noDrawableFaces: kind === "model" && raw.nd === true,
        modelRecovery: kind === "model" ? modelRecoveryForRaw(raw) : null,
        collision: kind === "model" && raw.cl ? raw.cl : null,
        // A Sprite image has no file: it is a crop of this texture.
        cropOf: String(raw.crop || ""),
        pixelSize: raw.iw && raw.ih ? `${raw.iw}\u00d7${raw.ih}` : "",
        name: raw.cl ? `${stem}.${ext}` : name,
        dir,
        variantScope,
        container,
        resourcePaths,
        source,
        ext,
        stem,
        rawStem: stemInfo.rawStem,
        pathId: stemInfo.pathId || String(raw.pid || ""),
        contentHash: String(raw.h || raw.hash || raw.sha256 || ""),
        fbxContentHash: ext === "fbx" ? String(raw.fc || "") : "",
        fbxVariantHash: ext === "fbx" ? String(raw.fv || "") : "",
        exactFileDuplicate: String(raw.d || ""),
        family: stripAssetLodSuffix(stem),
        familyKey: `${source}::${groupInfo.key}`.toLowerCase(),
        groupKey: groupInfo.key,
        groupLabel: groupInfo.label,
        groupRaw: groupInfo.raw,
        lod,
        imageCategory,
        imageExtraCategories,
        materialLike,
        modelCategories,
        previewRel: String(raw.p || ""),
        // Animator FBX named after a generic object (Actor, offset): the scene root it belongs to.
        sceneRoot: kind === "model" ? String(raw.fr || "") : "",
        // Timelines keep their actors and effects under sibling `<name>_Actor` / `<name>_Effect` roots.
        sceneGroup: kind === "model" ? String(raw.fr || "").replace(/_(?:Actor|Effect)$/i, "") : "",
        searchText: "",
        variantLabel: "",
        grouped: false,
        duplicateCount: 1,
        rawRels: [rel],
      };
    }).filter(Boolean);

    const stemsByScope = new Map();
    for (const entry of hydrated) {
      if (!supportsAssetVariants(entry.kind)) continue;
      const scopeKey = `${entry.kind}::${entry.variantScope || entry.dir}`.toLowerCase();
      let scope = stemsByScope.get(scopeKey);
      if (!scope) {
        scope = new Set();
        stemsByScope.set(scopeKey, scope);
      }
      scope.add(entry.stem.toLowerCase());
    }

    const sceneRootCounts = new Map();
    for (const entry of hydrated) {
      if (!entry.sceneGroup) continue;
      const rootKey = `${entry.source}::${entry.sceneGroup}`.toLowerCase();
      sceneRootCounts.set(rootKey, (sceneRootCounts.get(rootKey) || 0) + 1);
    }
    // An Animator on the scene root itself carries no `fr`: its own name is the root.
    for (const entry of hydrated) {
      if (entry.sceneGroup || entry.kind !== "model" || entry.ext !== "fbx" || entry.dir !== "Animator") continue;
      const group = entry.stem.replace(/_(?:Actor|Effect)$/i, "");
      const rootKey = `${entry.source}::${group}`.toLowerCase();
      if (!sceneRootCounts.has(rootKey)) continue;
      entry.sceneRoot = entry.stem;
      entry.sceneGroup = group;
      sceneRootCounts.set(rootKey, sceneRootCounts.get(rootKey) + 1);
    }

    const groupedFamilies = new Set();
    const suffixedEntries = new Map();
    const suffixedFamilyVariants = new Map();
    for (const entry of hydrated) {
      if (!supportsAssetVariants(entry.kind)) continue;
      const scopeKey = `${entry.kind}::${entry.variantScope || entry.dir}`.toLowerCase();
      const suffixFamily = inferGroupedFamily(entry);
      if (!suffixFamily) continue;
      const familyKey = `${scopeKey}::${suffixFamily.parentStem}`.toLowerCase();
      let labels = suffixedFamilyVariants.get(familyKey);
      if (!labels) {
        labels = new Set();
        suffixedFamilyVariants.set(familyKey, labels);
      }
      labels.add(String(suffixFamily.suffixLabel || "").toLowerCase());
    }

    for (const entry of hydrated) {
      if (!supportsAssetVariants(entry.kind)) continue;
      const scopeKey = `${entry.kind}::${entry.variantScope || entry.dir}`.toLowerCase();
      if (entry.lod !== null) {
        groupedFamilies.add(`${scopeKey}::${entry.family}`.toLowerCase());
        continue;
      }

      const suffixFamily = inferGroupedFamily(entry);
      if (!suffixFamily) continue;
      const parentStem = suffixFamily.parentStem;
      const suffixLabel = suffixFamily.suffixLabel;
      if (!parentStem || !suffixLabel) continue;

      const scope = stemsByScope.get(scopeKey);
      const familyKey = `${scopeKey}::${parentStem}`.toLowerCase();
      const hasBaseEntry = !!(scope && scope.has(parentStem.toLowerCase()));
      const siblingSuffixes = suffixedFamilyVariants.get(familyKey);
      const hasTextureSet = !!(siblingSuffixes && siblingSuffixes.size > 1);
      if (!hasBaseEntry && !hasTextureSet) continue;
      groupedFamilies.add(familyKey);
      suffixedEntries.set(entry.rel, { parentStem, suffixLabel });
    }

    for (const entry of hydrated) {
      const scopeKey = `${entry.kind}::${entry.variantScope || entry.dir}`.toLowerCase();
      const suffixed = suffixedEntries.get(entry.rel);
      const ownFamilyKey = `${scopeKey}::${entry.stem}`.toLowerCase();
      const lodFamilyKey = `${scopeKey}::${entry.family}`.toLowerCase();
      const suffixFamilyKey = suffixed ? `${scopeKey}::${suffixed.parentStem}`.toLowerCase() : "";

      // Distinct FBX content stays separate; only LOD levels of one
      // prefab form a variant set, as for OBJ meshes. A prefab name's
      // trailing number is part of the name, so FBX skip suffix families.
      if (supportsAssetVariants(entry.kind) && entry.lod !== null && groupedFamilies.has(lodFamilyKey)) {
        entry.family = entry.family;
        entry.grouped = true;
        entry.variantLabel = `LOD ${entry.lod}`;
      } else if (supportsAssetVariants(entry.kind) && entry.ext !== "fbx" && suffixed && groupedFamilies.has(suffixFamilyKey)) {
        entry.family = suffixed.parentStem;
        entry.grouped = true;
        entry.variantLabel = suffixed.suffixLabel;
      } else if (supportsAssetVariants(entry.kind) && entry.ext !== "fbx" && groupedFamilies.has(ownFamilyKey)) {
        entry.family = entry.stem;
        entry.grouped = true;
        entry.variantLabel = entry.name;
      } else {
        entry.family = entry.stem;
        entry.grouped = false;
        entry.variantLabel = entry.name;
      }

      const familyGroupInfo = deriveAssetGroupInfo(entry.kind, entry.family, entry.ext);
      entry.groupKey = familyGroupInfo.key;
      entry.groupLabel = familyGroupInfo.label;
      entry.groupRaw = familyGroupInfo.raw;
      entry.familyKey = `${entry.source}::${familyGroupInfo.key}`.toLowerCase();
      // The path fields below already carry every file name except these;
      // walking the whole entry for file names cost seconds on 200k rows.
      entry.searchText = [
        window.WebUI.linkedFileSearchText(entry.cropOf, entry.previewRel, entry.collision),
        collisionEvidenceSearchTerms(entry.collision),
        entry.variantScope,
        entry.familyKey,
        entry.rel,
        entry.name,
        entry.dir,
        entry.source,
        entry.groupKey,
        entry.groupLabel,
        entry.groupRaw,
        entry.sceneRoot,
        entry.container,
        ...entry.resourcePaths,
        entry.rawStem,
        entry.pathId,
        entry.contentHash,
        entry.family,
        entry.variantLabel,
        entry.imageCategory,
        ...(entry.imageExtraCategories || []),
        ...(entry.modelCategories || []),
        entry.materialLike ? "material material-like texture engine" : "",
        entry.collision ? "collision cooked physics" : "",
        entry.ext,
        entry.kind,
      ].join(" ").toLowerCase();
    }

    const rawEntryByRel = new Map(hydrated.map((entry) => [entry.rel, entry]));
    return groupAssetEntries(collapseDuplicateAssetEntries(hydrated), rawEntryByRel);
  }

  function collisionEvidenceSearchTerms(collision) {
    const authored = collision?.authored;
    const ownerTerms = authored?.owners?.length ? [
      "authored owner hierarchy 存储归属 碰撞体层级",
      ...authored.owners.flatMap((owner) => owner.hierarchy.map((node) => node.name)),
    ].join(" ") : "";
    const runtime = collision?.runtime;
    const modelTerms = collision?.models?.records?.length ? "configured model source 定义场景" : "";
    const prefabTerms = collision?.prefabs?.assemblies?.length ? "assembly prefab 组合预览" : "";
    const boxTerms = collision?.prefabs?.assemblies?.some((a) => a.boxColliderCount > 0) ? "stored box BoxCollider 存储盒形" : "";
    const rendererTerms = collision?.renderers?.prefabs?.length ? ["MeshRenderer MeshFilter material slots 渲染组件 材质槽",
      ...collision.renderers.prefabs.flatMap((p) => p.records.flatMap((r) => [
        ...r.hierarchy.map((n) => n.name), r.mesh.target?.name || "", ...r.materials.map((m) => m.target?.name || "")]))].join(" ") : "";
    if (!runtime?.queryObserved) return `${ownerTerms} ${modelTerms} ${prefabTerms} ${boxTerms} ${rendererTerms}`;
    const counts = runtime.counts;
    return [
      ownerTerms,
      modelTerms,
      prefabTerms,
      boxTerms,
      rendererTerms,
      "observed query 已观察查询",
      counts.movementResults ? "movement result 移动结果" : "",
      counts.acceptedFilterCandidates ? "accepted filter 已接受过滤" : "",
      counts.completeArraySamples ? "complete arrays 完整数组" : "",
      counts.prefixArraySamples ? "captured prefix 捕获前缀" : "",
    ].join(" ");
  }

  function assetContentHash(entry) {
    return String(entry && (entry.contentHash || entry.hash || "") || "").trim();
  }

  function assetSameHashRels(entry) {
    if (!assetContentHash(entry)) return [];
    if (Array.isArray(entry && entry.sameHashFiles) && entry.sameHashFiles.length) {
      return entry.sameHashFiles.map((item) => item.rel || item).filter(Boolean);
    }
    return (entry && entry.rawRels || [entry && entry.rel]).filter(Boolean);
  }

  function formatAssetRelSummary(rels, limit = 32) {
    const values = Array.from(new Set((rels || []).filter(Boolean)));
    if (values.length <= limit) return values.join(", ");
    return `${values.slice(0, limit).join(", ")} ... +${values.length - limit}`;
  }
  function pathIdVariantLabel(entry, index = 0) {
    const pathLabel = entry?.pathId ? `p${entry.pathId}` : (entry?.name || `File ${index + 1}`);
    const baseLabel = entry?.variantLabel && ![entry.name, pathLabel].includes(entry.variantLabel) ? entry.variantLabel : "";
    return baseLabel ? `${baseLabel} / ${pathLabel}` : pathLabel;
  }

  function rawFileVariant(entry, index = 0) {
    const variant = {
      ...entry,
      duplicateCount: 1,
      rawRels: [entry.rel],
      sameHashFiles: assetContentHash(entry) ? [{ rel: entry.rel, hash: assetContentHash(entry) }] : undefined,
      variantLabel: pathIdVariantLabel(entry, index),
    };
    delete variant.variants;
    return variant;
  }

  function collapseDuplicateAssetEntries(entries) {
    // Either exact file equality or the naming-independent content key can
    // join FBX copies. A missing/different `fc` must not split equal bytes.
    const fbxParents = new Map();
    const fbxKeys = (entry) => [
      entry.fbxContentHash ? `fbx-content::${entry.fbxContentHash}` : "",
      assetContentHash(entry) ? `fbx-file::${assetContentHash(entry)}` : "",
    ].filter(Boolean);
    const fbxRoot = (key, parents = fbxParents) => {
      const trail = [];
      while (parents.get(key) !== key) {
        trail.push(key);
        key = parents.get(key);
      }
      for (const prior of trail) parents.set(prior, key);
      return key;
    };
    for (const entry of entries) {
      if (entry.ext !== "fbx") continue;
      const keys = fbxKeys(entry);
      for (const key of keys) if (!fbxParents.has(key)) fbxParents.set(key, key);
      if (keys.length === 2) fbxParents.set(fbxRoot(keys[1]), fbxRoot(keys[0]));
    }
    const buckets = new Map();
    for (const entry of entries) {
      const hash = assetContentHash(entry);
      const identity = supportsAssetVariants(entry.kind) ? entry.stem : entry.rel;
      // `fc` ignores instance placement, pose and bind matrices as well as labels.
      // `h` still means the full-file hash of the unchanged original.
      const key = entry.ext === "fbx"
        ? (fbxKeys(entry).length ? fbxRoot(fbxKeys(entry)[0]) : `rel::${entry.rel}`.toLowerCase())
        : supportsAssetVariants(entry.kind)
        ? `${entry.kind}::${entry.ext}::${entry.source}::${entry.stem}::${entry.sceneRoot || ""}::${entry.collision?.key || "render"}::${entry.noDrawableFaces ? "empty" : "geometry"}`.toLowerCase()
        : (hash ? `hash::${hash}` : `${entry.kind}::${entry.ext}::${entry.source}::${identity}`.toLowerCase());
      let bucket = buckets.get(key);
      if (!bucket) {
        bucket = [];
        buckets.set(key, bucket);
      }
      bucket.push(entry);
    }

    const deduped = [];
    for (const bucket of buckets.values()) {
      bucket.sort((a, b) => compareAssets(a, b, "path"));
      const primary = { ...bucket[0] };
      primary.duplicateCount = bucket.length;
      primary.rawRels = bucket.map((entry) => entry.rel);
      if (assetContentHash(primary)) {
        primary.sameHashFiles = bucket.filter((entry) => assetContentHash(entry) === assetContentHash(primary)).flatMap((entry) => (entry.rawRels || [entry.rel]).map((rel) => ({ rel, hash: assetContentHash(entry) })));
      }
      if (primary.ext === "fbx") {
        primary.resourcePaths = Array.from(new Set(bucket.flatMap((entry) => entry.resourcePaths)));
        if (bucket.length > 1) {
          primary.resourceFiles = primary.rawRels;
        }
        primary.searchText = bucket.map((entry) => entry.searchText).join(" ");
        const variantParents = new Map(bucket.filter((entry) => entry.fbxVariantHash)
          .map((entry) => [entry.fbxVariantHash, entry.fbxVariantHash]));
        const variantRoot = (key) => fbxRoot(key, variantParents);
        const keysByHash = new Map();
        for (const entry of bucket) {
          const hash = assetContentHash(entry);
          if (!entry.fbxVariantHash || !hash) continue;
          const previous = keysByHash.get(hash);
          if (previous) variantParents.set(variantRoot(entry.fbxVariantHash), variantRoot(previous));
          else keysByHash.set(hash, entry.fbxVariantHash);
        }
        const variantKeys = new Set(Array.from(variantParents.keys(), variantRoot));
        if (variantKeys.size > 1) {
          const variantBuckets = new Map();
          for (const entry of bucket) {
            const known = entry.fbxVariantHash || keysByHash.get(assetContentHash(entry));
            const key = known ? variantRoot(known) : `file::${entry.rel}`;
            if (!variantBuckets.has(key)) variantBuckets.set(key, []);
            variantBuckets.get(key).push(entry);
          }
          primary.variants = Array.from(variantBuckets.values(), (files) => {
            const variant = { ...files[0] };
            variant.rawRels = files.map((file) => file.rel);
            variant.duplicateCount = files.length;
            variant.resourcePaths = Array.from(new Set(files.flatMap((file) => file.resourcePaths)));
            variant.resourceFiles = variant.rawRels;
            variant.sameHashFiles = files.filter((file) => assetContentHash(file) === assetContentHash(variant))
              .map((file) => ({ rel: file.rel, hash: assetContentHash(file) }));
            variant.searchText = files.map((file) => file.searchText).join(" ");
            variant.variantLabel = variant.lod === null ? variant.stem : `LOD ${variant.lod} / ${variant.stem}`;
            return variant;
          });
          const labels = new Map();
          for (const variant of primary.variants) labels.set(variant.variantLabel, (labels.get(variant.variantLabel) || 0) + 1);
          for (const variant of primary.variants) {
            if (labels.get(variant.variantLabel) > 1) variant.variantLabel += ` / p${variant.pathId}`;
          }
          primary.fbxPoseVariants = true;
          primary.resourceFiles = primary.rawRels;
          primary.variantCount = primary.variants.length;
          primary.variantSummary = summarizeVariantLabels(primary.variants);
          primary.size = primary.variants.reduce((sum, variant) => sum + variant.size, 0);
        }
        deduped.push(primary);
        continue;
      }
      if (bucket.length > 1) {
        primary.variants = bucket.map(rawFileVariant);
        const variantsByHash = new Map();
        for (const variant of primary.variants) {
          const variantHash = assetContentHash(variant);
          if (!variantHash) continue;
          if (!variantsByHash.has(variantHash)) variantsByHash.set(variantHash, []);
          variantsByHash.get(variantHash).push(variant);
        }
        for (const [variantHash, variants] of variantsByHash.entries()) {
          if (variants.length <= 1) continue;
          const sameHashFiles = variants.map((variant) => ({ rel: variant.rel, hash: variantHash }));
          for (const variant of variants) variant.sameHashFiles = sameHashFiles;
        }
        {
          const exactCopies = new Map();
          primary.variants = primary.variants.filter((variant) => {
            const key = variant.exactFileDuplicate;
            if (!key) return true;
            const existing = exactCopies.get(key);
            if (!existing) {
              exactCopies.set(key, variant);
              return true;
            }
            existing.rawRels.push(...variant.rawRels);
            existing.duplicateCount = existing.rawRels.length;
            existing.searchText = `${existing.searchText} ${variant.searchText}`;
            return false;
          });
        }
        primary.variantCount = primary.variants.length;
        primary.variantSummary = summarizeVariantLabels(primary.variants);
        // A Sprite crop can be the primary alias but has no file bytes itself.
        // Sort the displayed group by all of its published variant files.
        primary.size = primary.variants.reduce((sum, variant) => sum + variant.size, 0);
        primary.searchText = [
          primary.searchText,
          ...bucket.slice(1).flatMap((entry) => [entry.rel, entry.dir, entry.pathId, entry.name]),
          ...primary.variants.map((variant) => variant.variantLabel),
        ].join(" ").toLowerCase();
      }
      deduped.push(primary);
    }

    return deduped;
  }

  function groupAssetEntries(entries, rawEntryByRel = new Map()) {
    const groupedEntries = [];
    const entryByRel = new Map();
    const assetGroups = new Map();

    for (const entry of entries) {
      if (!entry.grouped) {
        groupedEntries.push(entry);
        for (const rel of entry.rawRels || [entry.rel]) {
          entryByRel.set(rel, entry);
        }
        continue;
      }

      const scopeDir = entry.variantScope || entry.dir;
      const key = `${entry.kind}::${entry.ext}::${scopeDir.toLowerCase()}::${entry.family.toLowerCase()}::${entry.noDrawableFaces ? "empty" : "geometry"}`;
      let group = assetGroups.get(key);
      if (!group) {
        group = {
          kind: entry.kind,
          noDrawableFaces: entry.noDrawableFaces,
          collision: entry.collision,
          rel: entry.rel,
          size: 0,
          name: `${entry.family}.${entry.ext}`,
          dir: scopeDir,
          variantScope: scopeDir,
          source: entry.source,
          ext: entry.ext,
          stem: entry.family,
          family: entry.family,
          familyKey: entry.familyKey,
          groupKey: entry.groupKey,
          groupLabel: entry.groupLabel,
          groupRaw: entry.groupRaw,
          lod: null,
          imageCategory: "other",
          imageExtraCategories: [],
          materialLike: false,
          modelCategories: [],
          variantCount: 0,
          duplicateCount: 0,
          contentHash: "",
          variantSummary: "",
          searchText: "",
          rawRels: [],
          variants: [],
        };
        assetGroups.set(key, group);
      }
      if (Array.isArray(entry.variants) && entry.variants.length) {
        if (entry.fbxPoseVariants) group.fbxPoseVariants = true;
        for (const variant of entry.variants) {
          group.variants.push({
            ...variant,
            grouped: true,
            family: entry.family,
            familyKey: entry.familyKey,
            groupKey: entry.groupKey,
            groupLabel: entry.groupLabel,
            groupRaw: entry.groupRaw,
          });
        }
      } else {
        group.variants.push(entry);
      }
    }

    for (const group of assetGroups.values()) {
      if (group.ext === "fbx" && group.variants.length === 1) {
        const entry = { ...group.variants[0], grouped: false };
        groupedEntries.push(entry);
        for (const rel of entry.rawRels) entryByRel.set(rel, entry);
        continue;
      }
      group.variants.sort(compareVariants);
      group.rel = group.variants[0].rel;
      group.size = group.variants.reduce((sum, variant) => sum + variant.size, 0);
      group.imageCategory = group.kind === "image" ? chooseImageCategory(group.variants) : "";
      group.imageExtraCategories = group.kind === "image" ? chooseImageExtraCategories(group.variants) : [];
      group.materialLike = group.kind === "image" && group.variants.some((variant) => variant.materialLike);
      group.modelCategories = group.kind === "model" ? chooseModelCategories(group.variants) : [];
      group.variantCount = group.variants.length;
      group.rawRels = group.variants.flatMap((variant) => variant.rawRels || [variant.rel]);
      if (group.fbxPoseVariants) {
        group.resourceFiles = group.rawRels;
        group.resourcePaths = Array.from(new Set(group.variants.flatMap((variant) => variant.resourcePaths || [])));
      }
      group.duplicateCount = group.rawRels.length;
      group.variantSummary = summarizeVariantLabels(group.variants);
      group.searchText = [
        group.name,
        group.dir,
        group.source,
        group.groupKey,
        group.groupLabel,
        group.groupRaw,
        group.family,
        group.imageCategory,
        ...(group.imageExtraCategories || []),
        ...(group.modelCategories || []),
        group.materialLike ? "material material-like texture engine" : "",
        ...group.variants.map((variant) => variant.searchText),
      ].join(" ").toLowerCase();
      groupedEntries.push(group);
      for (const rel of group.rawRels) {
        entryByRel.set(rel, group);
      }
    }

    return {
      entries: groupedEntries,
      entryByRel,
      rawEntryByRel,
    };
  }

  function compareVariants(a, b) {
    const aIsBase = a.lod === null && a.stem.toLowerCase() === a.family.toLowerCase();
    const bIsBase = b.lod === null && b.stem.toLowerCase() === b.family.toLowerCase();
    if (aIsBase !== bIsBase) return aIsBase ? -1 : 1;
    const lodA = a.lod === null ? Number.POSITIVE_INFINITY : a.lod;
    const lodB = b.lod === null ? Number.POSITIVE_INFINITY : b.lod;
    return (lodA - lodB) || a.variantLabel.localeCompare(b.variantLabel) || a.rel.localeCompare(b.rel);
  }

  function summarizeVariantLabels(variants) {
    const labels = variants.map((variant) => {
      return variant.variantLabel || variant.name;
    });
    return labels.join(", ");
  }

  function hasHiddenDuplicateFiles(entry) {
    if (!entry) return false;
    const visibleCount = Array.isArray(entry.variants) ? entry.variants.length : 1;
    return Number(entry.duplicateCount || visibleCount) > visibleCount;
  }

  function deriveAssetGroupInfo(kind = "", stem = "", ext = "") {
    const modelGroup = deriveModelGroupInfo(kind, stem, ext);
    if (modelGroup) return modelGroup;

    const originalStem = assetGroupStem(kind, stem).trim();
    const groupStem = stripSharedAssetPrefix(originalStem);
    if (!groupStem) {
      return { key: "(root)", label: "(root)", raw: "" };
    }
    return {
      key: groupStem.toLowerCase(),
      label: groupStem,
      raw: originalStem && originalStem !== groupStem ? originalStem : "",
    };
  }

  function seedAssetExpansions() {
    if (ASSET_STATE.expanded.size) return;
    const sources = Array.from(new Set(ASSET_STATE.entries.map((entry) => entry.source).filter(Boolean)));
    for (const source of sources) {
      ASSET_STATE.expanded.add(source);
    }
  }

  function syncFilterSectionActiveCounts() {
    window.WebUI.setFilterSectionActiveCounts?.({
      "asset-basic": (ASSET_STATE.filters.q ? 1 : 0) + (ASSET_STATE.filters.sort === "path" ? 0 : 1),
    });
  }

  function renderEmptyModelTag() {
    window.WebUI.filters.buildChips("#asset-empty-model-filter", [{
      value: "empty-models",
      label: assetUiText("emptyModelTag"),
      count: ASSET_STATE.entries.filter((entry) => entry.noDrawableFaces).length,
    }, {
      value: "collision", label: assetUiText("collisionTag"),
      count: ASSET_STATE.entries.filter((entry) => entry.collision).length,
    }], {
      active: new Set([
        ...(ASSET_STATE.filters.showEmptyModels ? ["empty-models"] : []),
        ...(ASSET_STATE.filters.showCollision ? ["collision"] : []),
      ]),
      className: "asset-filter-chip",
      title: (value) => value === "collision" && ASSET_STATE.collisionStatus?.diagnostic
        ? assetUiText("collisionUnavailable", { reason: ASSET_STATE.collisionStatus.diagnostic })
        : value === "collision" && ASSET_STATE.collisionStatus?.runtime?.status === "unavailable" && ASSET_STATE.collisionStatus.runtime.diagnostic
          ? assetUiText("collisionRuntimeUnavailable", { reason: ASSET_STATE.collisionStatus.runtime.diagnostic })
        : value === "collision" && ASSET_STATE.collisionStatus?.authored?.status === "unavailable" && ASSET_STATE.collisionStatus.authored.diagnostic
          ? assetUiText("collisionAuthoredUnavailable", { reason: ASSET_STATE.collisionStatus.authored.diagnostic })
        : value === "collision" && ASSET_STATE.collisionStatus?.authored?.models?.status === "unavailable"
          ? assetUiText("collisionModelUnavailable", { reason: ASSET_STATE.collisionStatus.authored.models.diagnostic })
        : value === "collision" && ASSET_STATE.collisionStatus?.authored?.prefabs?.status === "unavailable"
          ? assetUiText("collisionPrefabUnavailable", { reason: ASSET_STATE.collisionStatus.authored.prefabs.diagnostic })
        : value === "collision" && ASSET_STATE.collisionStatus?.authored?.boxes?.status === "unavailable"
          ? assetUiText("collisionBoxUnavailable", { reason: ASSET_STATE.collisionStatus.authored.boxes.diagnostic })
        : value === "collision" && ASSET_STATE.collisionStatus?.authored?.renderers?.status === "unavailable"
          ? assetUiText("collisionRendererUnavailable", { reason: ASSET_STATE.collisionStatus.authored.renderers.diagnostic })
        : assetUiText(value === "collision" ? "collisionHint" : "emptyModelHint"),
      onToggle: (value, { on }) => {
        ASSET_STATE.filters[value === "collision" ? "showCollision" : "showEmptyModels"] = on;
        applyAssetFilters();
      },
    });
  }

  function applyAssetFilters() {
    renderEmptyModelTag();
    syncFilterSectionActiveCounts();
    const filters = ASSET_STATE.filters;
    const tokens = window.WebUI.parseQuery(filters.q);
    const scores = new Map();

    // With no chip active the facet pass keeps every entry, so skip it.
    const visibleEntries = ASSET_STATE.entries.filter((entry) =>
      (filters.showEmptyModels || !entry.noDrawableFaces) && (filters.showCollision || !entry.collision));
    const faceted = ASSET_STATE.facets.isFiltered() ? ASSET_STATE.facets.filter(visibleEntries) : visibleEntries;
    ASSET_STATE.filtered = !tokens.length ? faceted.slice() : faceted.filter((entry) => {
      const score = window.WebUI.queryScore(entry.searchText, tokens);
      if (score > 0) scores.set(entry, score);
      return score > 0;
    });

    ASSET_STATE.searchTokens = tokens;
    ASSET_STATE.searchScores = tokens.length ? scores : null;
    const byOrder = window.WebUI.sorting.comparator("asset-sort", (a, b) => compareAssets(a, b, filters.sort));
    // Explicit sorts take precedence over multi-word search relevance.
    ASSET_STATE.filtered.sort(filters.sort === "path" && tokens.length > 1
      ? (a, b) => ((scores.get(b) || 0) - (scores.get(a) || 0)) || byOrder(a, b)
      : byOrder);
    $("#asset-shown").textContent = ASSET_STATE.filtered.length.toLocaleString();
    $("#asset-total").textContent = ASSET_STATE.entries.length.toLocaleString();
    rebuildAssetTree();
  }

  function compareAssets(a, b, sort) {
    if (sort === "size-desc") {
      return (b.size - a.size) || a.rel.localeCompare(b.rel);
    }
    if (sort === "size-asc") {
      return (a.size - b.size) || a.rel.localeCompare(b.rel);
    }
    if (sort === "name") {
      return a.name.localeCompare(b.name) || a.rel.localeCompare(b.rel);
    }
    return a.rel.localeCompare(b.rel);
  }

  function naturalCompare(a, b) {
    const ax = String(a || "").match(/(\D+|\d+)/g) || [];
    const bx = String(b || "").match(/(\D+|\d+)/g) || [];
    for (let index = 0; index < Math.max(ax.length, bx.length); index += 1) {
      const ai = ax[index];
      const bi = bx[index];
      if (ai === undefined) return -1;
      if (bi === undefined) return 1;
      const an = Number(ai);
      const bn = Number(bi);
      if (!Number.isNaN(an) && !Number.isNaN(bn)) {
        if (an !== bn) return an - bn;
      } else if (ai !== bi) {
        return ai < bi ? -1 : 1;
      }
    }
    return 0;
  }

  function sumAssetLeaves(node) {
    let count = 0;
    for (const group of Object.values(node)) {
      count += (group && Array.isArray(group.items)) ? group.items.length : 0;
    }
    return count;
  }

  function rebuildAssetTree({ resetScroll = true } = {}) {
    // Source/group headings would override a global size or name order.
    // Keep the tree for path browsing and flatten explicitly sorted results.
    if (ASSET_STATE.filters.sort !== "path" || (ASSET_STATE.searchTokens || []).length > 1) {
      rebuildFlatAssetSearch({ resetScroll });
      return;
    }

    const tree = {};
    const filteredEntries = ASSET_STATE.filtered;
    for (const entry of filteredEntries) {
      const source = entry.source || assetUiText("rootFolder");
      (tree[source] ??= {});
      const bucket = (tree[source][entry.groupKey] ??= {
        label: entry.groupLabel || assetUiText("rootFolder"),
        raw: entry.groupRaw || "",
        items: [],
      });
      bucket.items.push(entry);
    }

    const rows = [];
    let offset = 0;
    const autoExpand = !!ASSET_STATE.filters.q;

    const pushGroup = (level, path, label, count, raw = "") => {
      const expanded = autoExpand || ASSET_STATE.expanded.has(path);
      rows.push({
        type: "group",
        level,
        path,
        label,
        count,
        raw,
        top: offset,
        h: ASSET_GROUP_ROW_H,
        expanded,
      });
      offset += ASSET_GROUP_ROW_H;
      return expanded;
    };

    const pushItem = (entry, level = 2) => {
      rows.push({
        type: "item",
        level,
        entry,
        top: offset,
        h: ASSET_ITEM_ROW_H,
      });
      offset += ASSET_ITEM_ROW_H;
    };

    const sources = Object.keys(tree).sort(naturalCompare);
    for (const source of sources) {
      const sourcePath = source;
      if (!pushGroup(0, sourcePath, source, sumAssetLeaves(tree[source]))) continue;

      const groups = Object.keys(tree[source]).sort(naturalCompare);
      for (const groupKey of groups) {
        const group = tree[source][groupKey];
        if (group.items.length <= 1) {
          for (const entry of group.items) {
            pushItem(entry, 1);
          }
          continue;
        }

        const groupPath = `${source}/${groupKey}`;
        if (!pushGroup(1, groupPath, group.label, group.items.length, group.raw)) continue;
        for (const entry of group.items) {
          pushItem(entry, 2);
        }
      }
    }

    ASSET_STATE.rows = rows;
    ASSET_STATE.totalH = offset;
    $("#asset-list-spacer").style.height = `${offset}px`;
    if (resetScroll) $("#asset-list-wrap").scrollTop = 0;
    renderAssetList();
  }

  function rebuildFlatAssetSearch({ resetScroll = true } = {}) {
    // applyAssetFilters already ordered the matches by score, then sort order.
    const items = ASSET_STATE.filtered;

    const rows = [];
    let offset = 0;
    for (const entry of items) {
      rows.push({ type: "item", level: 0, entry, top: offset, h: ASSET_ITEM_ROW_H });
      offset += ASSET_ITEM_ROW_H;
    }

    ASSET_STATE.rows = rows;
    ASSET_STATE.totalH = offset;
    $("#asset-list-spacer").style.height = `${offset}px`;
    if (resetScroll) $("#asset-list-wrap").scrollTop = 0;
    renderAssetList();
  }

  function findFirstVisibleAssetRow(scrollTop) {
    const rows = ASSET_STATE.rows;
    let lo = 0;
    let hi = rows.length - 1;
    let answer = 0;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (rows[mid].top + rows[mid].h <= scrollTop) {
        lo = mid + 1;
      } else {
        answer = mid;
        hi = mid - 1;
      }
    }
    return answer;
  }

  function renderAssetList() {
    const wrap = $("#asset-list-wrap");
    const spacer = $("#asset-list-spacer");
    const list = $("#asset-list");
    if (!wrap || !spacer || !list) return;

    const total = ASSET_STATE.rows.length;
    spacer.style.height = `${ASSET_STATE.totalH}px`;
    if (!total) {
      const message = document.createElement("div");
      message.className = "asset-list-empty";
      message.setAttribute("role", "status");
      message.textContent = assetUiText("noMatchingAssets");
      list.replaceChildren(message);
      return;
    }

    const viewportHeight = wrap.clientHeight || 0;
    const scrollTop = wrap.scrollTop || 0;
    const startTop = Math.max(0, scrollTop - ASSET_OVERSCAN_PX);
    const endTop = scrollTop + viewportHeight + ASSET_OVERSCAN_PX;

    const fragment = document.createDocumentFragment();
    let index = findFirstVisibleAssetRow(startTop);
    while (index < total && ASSET_STATE.rows[index].top < endTop) {
      fragment.appendChild(renderAssetRow(ASSET_STATE.rows[index]));
      index += 1;
    }
    list.replaceChildren(fragment);
  }

  function renderAssetRow(row) {
    if (row.type === "group") return renderAssetGroupRow(row);
    return renderAssetItemRow(row);
  }

  function renderAssetGroupRow(row) {
    const div = document.createElement("div");
    div.className = `row group lvl-${row.level} asset-group-row` + (row.expanded ? " expanded" : "");
    div.dataset.path = row.path;
    div.style.top = `${row.top}px`;
    div.style.height = `${row.h}px`;
    div.style.paddingLeft = `${8 + row.level * 14}px`;
    const twisty = row.expanded ? "v" : ">";
    const label = row.label === "(root)" ? assetUiText("rootFolder") : row.label;
    div.innerHTML =
      `<span class="twisty">${twisty}</span>` +
      `<span class="group-main">` +
        `<span class="label" title="${escapeHtml(label)}">${escapeHtml(label)}</span>` +
        (row.raw ? `<span class="sub mono" title="${escapeHtml(row.raw)}">${escapeHtml(row.raw)}</span>` : "") +
      `</span>` +
      `<span class="group-count">${row.count}</span>`;
    return div;
  }

  function renderAssetItemRow(row) {
    const entry = row.entry;
    const div = document.createElement("div");
    div.className = "row asset-item-row";
    if (ASSET_STATE.selectedRel === entry.rel) div.classList.add("is-selected");
    div.dataset.rel = entry.rel;
    div.style.top = `${row.top}px`;
    div.style.height = `${row.h}px`;
    div.style.paddingLeft = `${8 + (row.level ?? 2) * 14}px`;

    const line1 = document.createElement("div");
    line1.className = "asset-row-line1";

    const badge = document.createElement("span");
    badge.className = `asset-badge ${assetBadgeClass(entry.kind)}`;
    badge.textContent = assetTypeLabel(entry.ext || entry.kind);
    line1.appendChild(badge);

    const name = document.createElement("div");
    name.className = "asset-row-name";
    name.textContent = entry.name;
    name.insertAdjacentHTML("beforeend", window.WebUI.updateBadges.fileHtml(assetFilePaths(entry)));
    line1.appendChild(name);

    const size = document.createElement("div");
    size.className = "asset-row-size";
    size.textContent = formatAssetSize(entry);
    line1.appendChild(size);

    const line2 = document.createElement("div");
    line2.className = "asset-row-line2";

    const dir = document.createElement("div");
    dir.className = "asset-row-dir";
    dir.textContent = entry.container || entry.dir || assetUiText("rootFolder");
    line2.appendChild(dir);

    const extra = document.createElement("div");
    extra.className = "asset-row-extra";
    if (Array.isArray(entry.variants)) {
      extra.textContent = [
        entry.source,
        formatAssetCategoryMeta(entry),
        assetUiText("variantsCount", { count: entry.variantCount }),
        hasHiddenDuplicateFiles(entry) ? assetUiText("copiesCount", { count: entry.duplicateCount }) : "",
      ]
        .filter(Boolean)
        .join(" / ");
    } else {
      extra.textContent = [
        entry.source,
        formatAssetCategoryMeta(entry),
        hasHiddenDuplicateFiles(entry) ? assetUiText("copiesCount", { count: entry.duplicateCount }) : "",
        entry.lod === null ? "" : `LOD ${entry.lod}`,
      ]
        .filter(Boolean)
        .join(" / ");
    }
    line2.appendChild(extra);

    div.appendChild(line1);
    div.appendChild(line2);
    return div;
  }

  function selectAsset(entry, { scrollIntoView = true, updateUrl = true, variantRel = "" } = {}) {
    ASSET_STATE.selectedRel = entry.rel;
    ASSET_STATE.selectedEntry = entry;
    ASSET_STATE.selectedVariantRel = resolveInitialVariantRel(entry, variantRel);
    expandAssetEntryPaths(entry);
    renderAssetList();
    if (scrollIntoView) scrollSelectedAssetIntoView(entry);
    if (updateUrl) updateUrlForSelectedAsset(getSelectedAssetRelForUrl());
    renderSelectedAsset();
  }

  function assetEntryTreePaths(entry) {
    if (!entry) return [];
    const source = entry.source || assetUiText("rootFolder");
    return [source, `${source}/${entry.groupKey}`];
  }

  function expandAssetEntryPaths(entry) {
    let changed = false;
    for (const path of assetEntryTreePaths(entry)) {
      if (!ASSET_STATE.expanded.has(path)) {
        ASSET_STATE.expanded.add(path);
        changed = true;
      }
    }
    if (changed) rebuildAssetTree({ resetScroll: false });
  }

  function toggleAssetPath(path) {
    const wrap = $("#asset-list-wrap");
    const prevScroll = wrap.scrollTop;
    if (ASSET_STATE.expanded.has(path)) ASSET_STATE.expanded.delete(path);
    else ASSET_STATE.expanded.add(path);
    rebuildAssetTree({ resetScroll: false });
    wrap.scrollTop = Math.min(prevScroll, ASSET_STATE.totalH);
    renderAssetList();
  }

  function applyInitialAssetSelection() {
    if (ASSET_STATE.initialAssetHandled) return;
    ASSET_STATE.initialAssetHandled = true;

    const rel = getAssetRelFromQuery();
    if (!rel) return;
    const entry = ASSET_STATE.entryByRel.get(rel);
    if (!entry) return;
    selectAsset(entry, { scrollIntoView: true, updateUrl: false, variantRel: rel });
  }

  function getAssetRelFromQuery() {
    const params = new URLSearchParams(window.location.search);
    return params.get("asset") || "";
  }

  function updateUrlForSelectedAsset(rel) {
    const url = new URL(window.location.href);
    if (rel) url.searchParams.set("asset", rel);
    else url.searchParams.delete("asset");
    if (ASSET_STATE.activeView === "assets") url.hash = "#assets";
    history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
  }

  function resolveInitialVariantRel(entry, requestedRel = "") {
    if (!entry || !Array.isArray(entry.variants)) return null;
    const findVariant = (rel) => rel && entry.variants.find((variant) => variant.rel === rel || variant.rawRels?.includes(rel));
    const requested = findVariant(requestedRel);
    if (requested) return requested.rel;
    const selected = findVariant(ASSET_STATE.selectedVariantRel);
    if (selected) return selected.rel;
    return entry.variants[0]?.rel || null;
  }

  function isVariantGroup(entry) {
    return !!(entry && Array.isArray(entry.variants) && entry.variants.length);
  }

  function getActiveVariant(entry = ASSET_STATE.selectedEntry) {
    if (!isVariantGroup(entry)) return null;
    return entry.variants.find((variant) => variant.rel === ASSET_STATE.selectedVariantRel) || entry.variants[0] || null;
  }

  function getActiveAssetFile(entry = ASSET_STATE.selectedEntry) {
    if (!entry) return null;
    if (isVariantGroup(entry)) return getActiveVariant(entry);
    return entry;
  }

  function getActiveModelFile(entry = ASSET_STATE.selectedEntry) {
    if (!entry || entry.kind !== "model") return null;
    if (isVariantGroup(entry)) return getActiveVariant(entry);
    return entry;
  }

  function getSelectedAssetRelForUrl() {
    const entry = ASSET_STATE.selectedEntry;
    if (!entry) return "";
    return getActiveAssetFile(entry)?.rel || entry.rel;
  }

  function scrollSelectedAssetIntoView(entry) {
    const wrap = $("#asset-list-wrap");
    if (!wrap) return;

    const row = ASSET_STATE.rows.find((candidate) => candidate.type === "item" && candidate.entry.rel === entry.rel);
    if (!row) return;

    const top = row.top;
    const bottom = row.top + row.h;
    if (top < wrap.scrollTop) {
      wrap.scrollTop = top;
    } else if (bottom > wrap.scrollTop + wrap.clientHeight) {
      wrap.scrollTop = bottom - wrap.clientHeight;
    }
  }

  function locateSelectedAsset() {
    const entry = ASSET_STATE.selectedEntry;
    if (!entry) return null;
    expandAssetEntryPaths(entry);
    renderAssetList();
    scrollSelectedAssetIntoView(entry);
    if (isMobileLayout()) $("#asset-left")?.scrollIntoView({ block: "start", behavior: "smooth" });
    return null;
  }

  function renderSelectedAsset() {
    window.WebUI.locateCurrent?.sync($("#asset-locate-current"), Boolean(ASSET_STATE.selectedEntry));
    const entry = ASSET_STATE.selectedEntry;
    if (!entry) {
      $("#asset-empty").hidden = false;
      $("#asset-detail").hidden = true;
      return;
    }

    $("#asset-empty").hidden = true;
    $("#asset-detail").hidden = false;
    const activeVariant = getActiveAssetFile(entry);
    $("#asset-detail-title").textContent = entry.name;
    $("#asset-detail-title").insertAdjacentHTML("beforeend", window.WebUI.updateBadges.fileHtml(assetFilePaths(activeVariant || entry)));
    $("#asset-detail-meta").textContent = activeVariant ? activeVariant.rel : entry.rel;
    $("#asset-open-raw").href = assetHref(activeVariant ? activeVariant.rel : entry.rel);
    renderCurrentFileDownload(entry);
    renderFacts(entry);
    renderRelated(entry);
    renderVariants(entry);
    renderRelations(entry);
    // The change record sits in the inspector beside the facts it describes;
    // the title badge covers this file, so only other linked files are marked.
    const detail = $("#asset-detail");
    detail.querySelectorAll(".version-update-files").forEach((node) => node.remove());
    $("#asset-inspector-label").insertAdjacentHTML("afterend", window.WebUI.updateBadges.fileDetails(activeVariant || entry));
    ASSET_STATE.detailToken += 1;
    resetAssetPreviewSurface();
    renderModelObjectToggles(null);
    window.WebUI.updateBadges.decorateFiles(detail, { exclude: activeVariant || entry });
    syncPreviewBackgroundControls(entry);

    // Flipbook effects whose frame switching is not exported get a recipe-driven
    // puppet below the preview (overrides/effect_puppets.json).
    window.WebUI.effectPuppet?.mount({
      entry: activeVariant || entry,
      entries: ASSET_STATE.entries,
      host: $("#asset-effect-puppet"),
      href: assetHref,
      locale: ASSET_STATE.uiLocale === "zh" ? "zh" : "en",
    });

    if (entry.kind === "image") {
      renderImagePreview(activeVariant || entry);
    } else if (entry.kind === "model") {
      renderModelPreview(entry);
    } else if (entry.kind === "video") {
      renderVideoPreview(activeVariant || entry);
    } else {
      renderFilePreview(activeVariant || entry);
    }
  }

  function formatAssetKindValue(entry, activeVariant = null) {
    const file = activeVariant || entry;
    const type = assetTypeLabel(file?.ext || entry.ext || entry.kind);
    return `${type} / ${assetKindLabel(entry.kind)}`;
  }

  function renderCurrentFileDownload(entry) {
    const link = $("#asset-download-current");
    if (!link) return;

    const activeFile = getActiveAssetFile(entry);
    const rel = activeFile?.rel || entry?.rel || "";
    if (!rel) {
      link.hidden = true;
      link.removeAttribute("href");
      link.removeAttribute("download");
      link.removeAttribute("title");
      return;
    }

    link.hidden = false;
    link.href = assetHref(rel);
    link.download = rel.split("/").pop() || "";
    link.title = rel;
    link.textContent = assetUiText("downloadCurrentFile");
  }

  // Exact table ownership only: the sidecar is keyed by the same normalized
  // stem the index carries, so a lookup either hits an exported row that names
  // this asset or the asset stays unowned. No prefix or family fallback.
  function assetTableOwnerSummary(entry) {
    if (entry?.collision) return "";
    const stem = String(entry?.stem || entry?.rawStem || "");
    const record = stem ? ASSET_STATE.tableOwners[stem] : null;
    const owners = (record && record.owners) || [];
    if (!owners.length) return "";
    const shown = owners.map((owner) => `${owner.table} / ${owner.row} (${owner.field})`);
    const total = Number(record.ownerCount || owners.length);
    return total > owners.length
      ? `${shown.join("; ")} ... +${total - owners.length}`
      : shown.join("; ");
  }

  // Exact PathID lookup of the shown file; a grouped entry's other variants
  // keep their own owners.
  function assetPrefabOwnerSummary(entry, activeVariant) {
    if (entry?.collision) return "";
    const pathId = String(activeVariant?.pathId || entry?.pathId || "").toUpperCase();
    const record = pathId ? ASSET_STATE.prefabOwners[pathId] : null;
    const owners = (record && record.owners) || [];
    if (!owners.length) return "";
    const text = ASSET_STATE.prefabOwnerStrings;
    const shown = owners.map(([container, reference]) => `${text[container] || "?"} (${text[reference] || "?"})`);
    const total = Number(record.ownerCount || owners.length);
    return total > owners.length
      ? `${shown.join("; ")} ... +${total - owners.length}`
      : shown.join("; ");
  }

  function renderFacts(entry) {
    const activeVariant = getActiveAssetFile(entry);
    const facts = [
      [assetUiText("factKind"), formatAssetKindValue(entry, activeVariant)],
      [assetUiText("factSource"), entry.source || assetUiText("none")],
      [assetUiText("factFolder"), entry.groupLabel || entry.groupRaw || (entry.groupKey === "(root)" ? assetUiText("rootFolder") : entry.groupKey)],
      [assetUiText("factSize"), formatAssetSize(entry)],
    ];
    if (entry.cropOf) facts.push([assetUiText("factCropOf"), entry.cropOf]);
    const activeFile = activeVariant || entry;
    const resourcePaths = (entry.fbxPoseVariants ? entry.resourcePaths : activeFile.resourcePaths) || [];
    if (resourcePaths.length) {
      facts.push([assetUiText(resourcePaths.length > 1 ? "factAssetPaths" : "factAssetPath"), resourcePaths.join("\n")]);
    }
    const resourceFiles = entry.fbxPoseVariants ? entry.resourceFiles : activeFile.resourceFiles;
    if (resourceFiles?.length > 1) {
      facts.push([assetUiText("factResourceFiles"), resourceFiles.join("\n")]);
    }
    if (activeFile.noDrawableFaces) facts.push([assetUiText("geometry"), assetUiText("emptyModelTag")]);
    if (activeFile.modelRecovery) facts.push([
      assetUiText("modelRecovery"), assetUiText("modelRecoveryGap", activeFile.modelRecovery),
    ]);
    if (activeFile.collision) {
      const collision = activeFile.collision;
      const identity = collision.identity;
      facts.push([assetUiText("geometry"), assetUiText(collision.kind === "convex" ? "collisionConvex" : "collisionTriangle")]);
      const runtime = collision.runtime;
      const evidence = [assetUiText("collisionDecoded")];
      if (runtime?.queryObserved) {
        const counts = runtime.counts;
        evidence.push(assetUiText("collisionQueryObserved", { count: counts.querySamples }));
        if (counts.movementResults) evidence.push(assetUiText("collisionMovement", { count: counts.movementResults, floor: counts.walkableFloorResults }));
        if (counts.acceptedFilterCandidates) evidence.push(assetUiText("collisionFilter", { count: counts.acceptedFilterCandidates }));
        if (counts.conditionalSurfaceSamples) evidence.push(assetUiText("collisionSurface", { count: counts.conditionalSurfaceSamples }));
        if (counts.excludedSweepPoints) evidence.push(assetUiText("collisionExcludedPoints", { count: counts.excludedSweepPoints }));
        const arrays = [];
        if (counts.completeArraySamples) arrays.push(assetUiText("collisionArraysComplete", { count: counts.completeArraySamples }));
        if (counts.prefixArraySamples) arrays.push(assetUiText("collisionArraysPrefix", { count: counts.prefixArraySamples }));
        if (arrays.length) evidence.push(arrays.join("\n"));
      } else {
        evidence.push(assetUiText("collisionNotObserved"));
      }
      evidence.push(assetUiText("collisionSolver"));
      facts.push([assetUiText("collisionEvidence"), evidence.join("\n")]);
      const owners = collision.authored?.owners || [];
      if (owners.length) {
        const prefabs = [...new Set(owners.flatMap((owner) => owner.prefabPaths))];
        if (prefabs.length) facts.push([assetUiText("collisionAuthoredOwners"), prefabs.join("\n")]);
        facts.push([assetUiText("collisionAuthoredHierarchy"), owners.map((owner) =>
          `${owner.hierarchy.map((node) => node.name).join(" / ")}\n${assetUiText("collisionAuthoredFlags", {
            enabled: assetUiText(owner.enabled ? "collisionAuthoredYes" : "collisionAuthoredNo"),
            active: assetUiText(owner.hierarchy.every((node) => node.active) ? "collisionAuthoredYes" : "collisionAuthoredNo"),
          })}`).join("\n\n") + `\n\n${assetUiText("collisionAuthoredBoundary")}`]);
      }
      const modelRecords = collision.models?.records || [];
      if (collision.prefabs?.assemblies?.length) {
        facts.push([assetUiText("collisionPrefabAssemblies"), ""]);
      }
      if (collision.renderers?.prefabs?.length) facts.push([assetUiText("collisionRenderers"), ""]);
      if (modelRecords.length) {
        const sources = new Map();
        for (const row of modelRecords) sources.set(JSON.stringify([row.source, row.gridOrdinal, row.ordinal, row.byteOffset]), row);
        const axes = (vector) => ["X", "Y", "Z"].map((axis) => typeof vector[axis] === "number" ? String(vector[axis]) : vector[axis].special).join(", ");
        facts.push([assetUiText("collisionModelSources"), [...sources.values()].map((row) =>
          `${row.source}\n${assetUiText("collisionModelRecord", { grid: row.uniqueId, ordinal: row.ordinal })}\n` +
          `${assetUiText("collisionModelPosition")}: [${axes(row.storedTransform.Pos)}]\n` +
          `${assetUiText("collisionModelRotation")}: [${axes(row.storedTransform.Rot)}]\n` +
          `${assetUiText("collisionModelScale")}: [${axes(row.storedTransform.Scl)}]`
        ).join("\n\n") + `\n\n${assetUiText("collisionModelBoundary")}`]);
      }
      facts.push([assetUiText("collisionIdentity"), `${identity.sourceFile} / PathID ${identity.pathId}\n${identity.sourceOriginalPath} @ ${identity.sourceOffset}`]);
      facts.push([assetUiText("collisionBuffer"), collision.bufferSha256]);
    }
    if (entry.kind === "image") {
      facts.push([assetUiText("factImageCategory"), formatAssetCategoryMeta(activeFile || entry)]);
      facts.push([
        assetUiText("factTextureRole"),
        (activeFile.materialLike || entry.materialLike)
          ? assetUiText("textureRoleMaterial")
          : assetUiText("textureRoleRegular"),
      ]);
    } else if (entry.kind === "model") {
      const modelCategories = assetCategoryValues(activeFile).length ? assetCategoryValues(activeFile) : assetCategoryValues(entry);
      if (modelCategories.length) {
        facts.push([assetUiText("factModelTags"), modelCategories.map(assetCategoryLabel).join(" / ")]);
      }
    }
    if (hasHiddenDuplicateFiles(entry)) {
      facts.push([assetUiText("factCopies"), String(entry.duplicateCount)]);
    }
    const activeHash = assetContentHash(activeFile);
    const sameHashRels = assetSameHashRels(activeFile);
    if (activeHash) facts.push([assetUiText("factHash"), activeHash]);
    if (sameHashRels.length > 1) facts.push([assetUiText("factSameHashFiles"), formatAssetRelSummary(sameHashRels)]);
    if (isVariantGroup(entry)) {
      facts.push([assetUiText("factLodVariants"), String(entry.variantCount)]);
      if (entry.fbxPoseVariants) facts.push([assetUiText("factVariantDifferences"), assetUiText("fbxPoseDifferences")]);
      facts.push([assetUiText("factSelectedRawFile"), activeVariant ? activeVariant.rel : entry.rel]);
      facts.push([assetUiText("factLodSet"), entry.variantSummary || assetUiText("none")]);
    }
    facts.push([assetUiText("factRelativePath"), activeVariant ? activeVariant.rel : entry.rel]);
    if (activeVariant?.previewRel && activeVariant.previewRel !== activeVariant.rel) {
      facts.push([assetUiText("factPreviewProxy"), activeVariant.previewRel]);
    }
    if ((activeVariant || entry).lod !== null) facts.push([assetUiText("factLod"), String((activeVariant || entry).lod)]);
    if (entry.family && entry.family !== entry.stem) facts.push([assetUiText("factFamily"), entry.family]);
    const tableOwnerSummary = assetTableOwnerSummary(entry);
    if (tableOwnerSummary) facts.push([assetUiText("factTableOwner"), tableOwnerSummary]);
    const prefabOwnerSummary = assetPrefabOwnerSummary(entry, activeVariant);
    if (prefabOwnerSummary) facts.push([assetUiText("factPrefabOwner"), prefabOwnerSummary]);

    const wrap = $("#asset-facts");
    const fragment = document.createDocumentFragment();
    for (const [label, value] of facts) {
      const item = document.createElement("div");
      item.className = "asset-fact";

      const factLabel = document.createElement("div");
      factLabel.className = "asset-fact-label";
      factLabel.textContent = label;
      item.appendChild(factLabel);

      const factValue = document.createElement("div");
      factValue.className = "asset-fact-value";
      if (String(value).includes("\n")) factValue.classList.add("asset-fact-multiline");
      if (label === assetUiText("factResourceFiles")) {
        for (const [index, rel] of resourceFiles.entries()) {
          if (index) factValue.appendChild(document.createTextNode("\n"));
          const link = document.createElement("a");
          link.href = assetHref(rel);
          link.download = rel.split("/").pop();
          link.textContent = rel;
          factValue.appendChild(link);
        }
      } else if (label === assetUiText("collisionPrefabAssemblies")) {
        for (const assembly of activeFile.collision.prefabs.assemblies) {
          const block = document.createElement("div");
          block.className = "asset-fact-multiline";
          block.textContent = assembly.prefabPaths.join("\n") + "\n" + assetUiText("collisionPrefabSummary", {
            count: assembly.colliderCount, disabled: assembly.storedDisabledCount,
            inactive: assembly.storedInactiveCount, missing: assembly.selectedMissingCount,
            meshes: assembly.meshColliderCount ?? assembly.colliderCount, boxes: assembly.boxColliderCount ?? 0,
          }) + "\n";
          for (const box of assembly.boxParts || []) {
            block.appendChild(document.createTextNode(box.hierarchy.map((n) => n.name).join(" / ") + "\n" +
              assetUiText("collisionBoxPart", {size:box.size.join(", "), center:box.center.join(", "),
                trigger:assetUiText(box.isTrigger ? "collisionAuthoredYes" : "collisionAuthoredNo")}) + "\n"));
          }
          const preview = document.createElement("button");
          preview.type = "button";
          preview.className = "asset-variant-chip";
          preview.textContent = assetUiText("collisionPrefabPreview");
          preview.addEventListener("click", () => renderCollisionAssemblyPreview(assembly));
          const download = document.createElement("a");
          download.href = assetHref(assembly.rel);
          download.download = assembly.rel.split("/").pop();
          download.textContent = assetUiText("collisionPrefabDownload");
          block.append(preview, document.createTextNode(" "), download);
          factValue.appendChild(block);
        }
        const reset = document.createElement("button");
        reset.type = "button";
        reset.className = "asset-variant-chip";
        reset.textContent = assetUiText("collisionPrefabReset");
        reset.addEventListener("click", () => renderModelPreview(entry));
        factValue.append(reset, document.createTextNode("\n" + assetUiText("collisionPrefabBoundary")));
      } else if (label === assetUiText("collisionRenderers")) {
        item.classList.add("asset-fact-renderer");
        const statusKeys = {exact_selected_target_identity:"collisionRendererExact", external_slot_unwitnessed:"collisionRendererUnwitnessed",
          external_target_outside_selection:"collisionRendererExternal", target_body_outside_selection:"collisionRendererExcluded",
          external_physical_target_ambiguous:"collisionRendererAmbiguous", mesh_filter_unavailable:"collisionRendererNoFilter", null:"collisionRendererNull",
          external_directory_unavailable:"collisionRenderDirectoryMissing", target_absent_from_complete_directory:"collisionRenderAbsent",
          exact_directory_target_body_unselected:"collisionRenderBodyUnselected"};
        const describe = (pointer) => [assetUiText(statusKeys[pointer.status] || "collisionRendererUnwitnessed"),
          pointer.target?.name || "",
          pointer.pathId !== undefined ? assetUiText("collisionRendererPointer", {file:pointer.fileId, path:pointer.pathId}) : "",
          pointer.target?.identity?.sourceFile || pointer.expectedCab || ""].filter(Boolean).join(" · ");
        for (const prefab of activeFile.collision.renderers.prefabs) {
          const block = document.createElement("div");
          block.className = "asset-fact-multiline";
          block.textContent = prefab.prefabPaths.join("\n") + "\n" + assetUiText("collisionRendererSummary", {
            count:prefab.records.length, meshes:prefab.records.filter((r) => r.mesh.status === "exact_selected_target_identity").length,
            slots:prefab.records.reduce((total, r) => total + r.materials.length, 0),
          }) + "\n";
          for (const assembly of prefab.renderAssemblies || []) {
            const preview = document.createElement("button"); preview.type = "button"; preview.className = "asset-variant-chip";
            preview.textContent = assetUiText(assembly.lodOrdinal === null ? "collisionRenderUngrouped" : "collisionRenderLOD", {lod:assembly.lodOrdinal});
            preview.addEventListener("click", () => renderDecodedObjPreview(assembly, "collisionRenderBoundary", "collisionRendererUnavailable"));
            const download = document.createElement("a"); download.href = assetHref(assembly.rel); download.download = assembly.rel.split("/").pop();
            download.textContent = assetUiText("collisionRenderDownload");
            block.append(preview, document.createTextNode(" "), download, document.createTextNode("\n" + assetUiText("collisionRenderMissing", {
              count:assembly.rendererCount, missing:assembly.selectedMissingCount}) + "\n"));
          }
          for (const renderer of prefab.records) {
            const details = document.createElement("details");
            const summary = document.createElement("summary");
            summary.textContent = assetUiText("collisionRendererRecord", {hierarchy:renderer.hierarchy.map((n) => n.name).join(" / "),
              slots:renderer.materials.length, enabled:assetUiText(renderer.enabled ? "collisionAuthoredYes" : "collisionAuthoredNo")});
            const refs = document.createElement("div");
            refs.textContent = [assetUiText("collisionRendererMesh") + ": " + describe(renderer.mesh),
              ...(renderer.lodMemberships || []).map((m) => assetUiText("collisionRenderMembership", {lod:m.ordinal, height:m.screenRelativeHeight})),
              ...renderer.materials.map((p, i) => assetUiText("collisionRendererSlot", {slot:i}) + ": " + describe(p))].join("\n");
            if (renderer.mesh.target?.asset) {
              const preview = document.createElement("button"); preview.type = "button"; preview.className = "asset-variant-chip";
              preview.textContent = assetUiText("collisionRenderPreview");
              preview.addEventListener("click", () => renderDecodedObjPreview(renderer.mesh.target.asset, "collisionRenderBoundary", "collisionRendererUnavailable"));
              refs.append(document.createTextNode("\n"), preview);
            }
            for (const [slot, material] of renderer.materials.entries()) {
              if (!material.target?.asset) continue;
              const link = document.createElement("a"); link.href = assetHref(material.target.asset.rel); link.download = material.target.asset.rel.split("/").pop();
              link.textContent = material.target.name + " · " + assetUiText("collisionRenderMaterial");
              refs.append(document.createTextNode("\n"), link);
              refs.appendChild(storedShaderDetails(material.target.asset));
              const textures = (material.target.storedTextures || []).filter((t) => t.reference.status !== "null");
              if (textures.length) {
                const textureDetails = document.createElement("details");
                const textureSummary = document.createElement("summary");
                textureSummary.textContent = assetUiText("collisionRenderTextures", {count:textures.length});
                textureDetails.appendChild(textureSummary);
                for (const texture of textures) {
                  const textureRow = document.createElement("div"); textureRow.className = "asset-stored-texture";
                  textureRow.textContent = texture.property + " · " + (texture.target?.name || texture.reference.status) + "\n" +
                    assetUiText("collisionRenderTextureUV", {uv:texture.uvSet, scale:[texture.scale.x, texture.scale.y].join(", "), offset:[texture.offset.x, texture.offset.y].join(", ")});
                  const preview = texture.target?.preview;
                  if (preview) {
                    const imageLink = document.createElement("a"); imageLink.href = assetHref(preview.rel); imageLink.target = "_blank"; imageLink.rel = "noopener";
                    const image = document.createElement("img"); image.src = imageLink.href; image.alt = texture.target.name; image.loading = "lazy";
                    image.width = Math.min(128, preview.width); image.height = Math.round(image.width * preview.height / preview.width);
                    imageLink.appendChild(image); textureRow.append(document.createTextNode("\n"), imageLink,
                      document.createTextNode("\n" + assetUiText("collisionRenderTextureInfo", {width:preview.width,height:preview.height,format:preview.format,mips:preview.mipCount,space:preview.storedColorSpace})));
                    if (renderer.mesh.target?.asset && (texture.uvSet === 0 && renderer.mesh.target.asset.hasUV0 || texture.uvSet === 1 && renderer.mesh.target.asset.hasUV1)) {
                      const channel = document.createElement("select"); channel.setAttribute("aria-label", assetUiText("collisionTextureChannel"));
                      for (const [i, name] of ["RGB", "R", "G", "B", "A"].entries()) {
                        const option = document.createElement("option"); option.value = i; option.textContent = name; channel.appendChild(option);
                      }
                      const inspect = document.createElement("button"); inspect.type = "button"; inspect.className = "asset-variant-chip";
                      inspect.textContent = assetUiText("collisionTextureInspect");
                      inspect.addEventListener("click", () => renderStoredTextureInspection({...renderer.mesh.target.asset,sourceMeshRawSha256:renderer.mesh.target.rawSha256}, texture, slot, Number(channel.value)));
                      textureRow.append(document.createTextNode("\n"), channel, inspect);
                    }
                  } else textureRow.appendChild(document.createTextNode("\n" + assetUiText("collisionRenderTextureUnavailable")));
                  textureDetails.appendChild(textureRow);
                }
                textureDetails.appendChild(document.createTextNode(assetUiText("collisionRenderTextureBoundary")));
                refs.appendChild(textureDetails);
              }
            }
            details.append(summary, refs); block.appendChild(details);
          }
          factValue.appendChild(block);
        }
        factValue.appendChild(document.createTextNode("\n" + assetUiText("collisionRendererBoundary") + "\n" + assetUiText("collisionRenderBoundary")));
      } else if (label === assetUiText("collisionModelSources")) {
        const names = new Map((activeFile.collision?.models?.records || []).filter((row) => row.dataName).map((row) => [row.source, row.dataName]));
        for (const [index, line] of String(value).split("\n").entries()) {
          if (index) factValue.appendChild(document.createTextNode("\n"));
          if (names.has(line)) {
            const link = document.createElement("a");
            link.href = window.WebUI.dataPageUrl({ store: "undecoded", group: "DynamicStreaming", name: names.get(line) });
            link.dataset.dataPageLink = "";
            link.textContent = line;
            factValue.appendChild(link);
          } else factValue.appendChild(document.createTextNode(line));
        }
      } else {
        factValue.textContent = value;
      }
      item.appendChild(factValue);

      fragment.appendChild(item);
    }
    wrap.replaceChildren(fragment);
  }

  function renderVariants(entry) {
    const outer = $("#asset-variants-wrap");
    const wrap = $("#asset-variants");
    if (!outer || !wrap) return;

    if (!isVariantGroup(entry) || entry.variants.length <= 1) {
      outer.hidden = true;
      wrap.replaceChildren();
      return;
    }

    const fragment = document.createDocumentFragment();
    for (const variant of entry.variants) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "asset-variant-chip";
      if (variant.rel === ASSET_STATE.selectedVariantRel) button.classList.add("is-active");
      button.textContent = variant.variantLabel || variant.name;
      button.title = [
        `${variant.rel} (${formatBytes(variant.size)})`,
        ...(variant.resourcePaths || []),
        hasHiddenDuplicateFiles(variant) ? assetUiText("copiesCount", { count: variant.duplicateCount }) : "",
      ].filter(Boolean).join(" / ");
      button.addEventListener("click", () => {
        ASSET_STATE.selectedVariantRel = variant.rel;
        updateUrlForSelectedAsset(variant.rel);
        renderSelectedAsset();
      });
      fragment.appendChild(button);
    }

    wrap.replaceChildren(fragment);
    outer.hidden = false;
  }

  function renderRelated(entry) {
    const related = ASSET_STATE.entries
      .filter((item) => item.familyKey === entry.familyKey && item.rel !== entry.rel)
      .sort((a, b) => compareAssets(a, b, "path"))
      .slice(0, 12);

    const wrap = $("#asset-related");
    const outer = $("#asset-related-wrap");
    if (!related.length) {
      outer.hidden = true;
      wrap.replaceChildren();
      return;
    }

    const fragment = document.createDocumentFragment();
    for (const item of related) {
      const block = document.createElement("div");
      block.className = "asset-related-item";

      const link = document.createElement("a");
      link.href = "#assets";
      link.textContent = item.rel;
      link.addEventListener("click", (ev) => {
        ev.preventDefault();
        selectAsset(item, { scrollIntoView: true });
      });
      block.appendChild(link);

      const meta = document.createElement("div");
      meta.className = "asset-related-meta";
      meta.textContent = assetUiText("relatedMeta", {
        kind: assetTypeLabel(item.ext || item.kind),
        size: formatAssetSize(item),
      });
      block.appendChild(meta);

      fragment.appendChild(block);
    }

    wrap.replaceChildren(fragment);
    outer.hidden = false;
  }

  function renderRelations(entry) {
    ASSET_STATE.relationsEntry = entry;
    if (!ASSET_STATE.relationsLoaded) {
      ensureAssetRelations().then(() => {
        if (ASSET_STATE.relationsEntry === entry) renderRelations(entry);
      });
    }
    const relation = collectEntryRelations(entry);

    renderRelationList(
      "#asset-materials-wrap",
      "#asset-materials",
      relation.materials || [],
      renderMaterialRelationItem,
    );
    renderRelationList(
      "#asset-textures-wrap",
      "#asset-textures",
      coalesceTextureRelations(relation.textures || []),
      renderTextureRelationItem,
    );

    const references = [
      ...(relation.referencedByModels || []).map((item) => ({ ...item, kind: "model" })),
      ...(relation.referencedByMaterials || []).map((item) => ({ ...item, kind: "material" })),
    ];
    renderRelationList(
      "#asset-references-wrap",
      "#asset-references",
      coalesceReferenceRelations(references),
      renderReferenceRelationItem,
    );
  }

  function collectEntryRelations(entry) {
    if (!isVariantGroup(entry)) {
      return ASSET_STATE.relations[entry?.rel] || {};
    }

    if (entry.kind !== "model") {
      return ASSET_STATE.relations[getActiveAssetFile(entry)?.rel] || {};
    }

    const merged = {
      materials: [],
      textures: [],
      referencedByModels: [],
      referencedByMaterials: [],
    };

    for (const variant of entry.variants) {
      const relation = ASSET_STATE.relations[variant.rel] || {};
      for (const field of Object.keys(merged)) {
        for (const item of relation[field] || []) {
          if (!merged[field].some((existing) => JSON.stringify(existing) === JSON.stringify(item))) {
            merged[field].push(item);
          }
        }
      }
    }

    return merged;
  }

  function renderRelationList(outerSelector, wrapSelector, items, renderItem) {
    const outer = $(outerSelector);
    const wrap = $(wrapSelector);
    if (!outer || !wrap) return;

    if (!items || !items.length) {
      outer.hidden = true;
      wrap.replaceChildren();
      return;
    }

    const fragment = document.createDocumentFragment();
    for (const item of items) {
      fragment.appendChild(renderItem(item));
    }
    wrap.replaceChildren(fragment);
    outer.hidden = false;
  }

  function coalesceTextureRelations(items) {
    const grouped = new Map();
    for (const item of items) {
      const key = `${item.rel || ""}\u0000${item.name || ""}`;
      let current = grouped.get(key);
      if (!current) {
        current = {
          ...item,
          slots: [],
        };
        grouped.set(key, current);
      }
      if (item.slot && !current.slots.includes(item.slot)) {
        current.slots.push(item.slot);
      }
    }
    return Array.from(grouped.values());
  }

  function coalesceReferenceRelations(items) {
    const grouped = new Map();
    for (const item of items) {
      const key = `${item.kind || ""}\u0000${item.rel || ""}\u0000${item.name || ""}`;
      let current = grouped.get(key);
      if (!current) {
        current = {
          ...item,
          slots: [],
        };
        grouped.set(key, current);
      }
      if (item.slot && !current.slots.includes(item.slot)) {
        current.slots.push(item.slot);
      }
    }
    return Array.from(grouped.values());
  }

  // Material documents live in the export's Unity store and open on the Data
  // page. Without a store reference the rel is shown as plain text.
  function createDataPageLink(rel) {
    const url = window.WebUI.dataPageUrlForRel?.(rel) || "";
    if (!url) {
      const label = document.createElement("div");
      label.textContent = rel;
      return label;
    }
    const link = document.createElement("a");
    link.href = url;
    link.dataset.dataPageLink = "1";
    link.title = assetUiText("openInDataPage");
    link.textContent = rel;
    return link;
  }

  function renderMaterialRelationItem(item) {
    const block = document.createElement("div");
    block.className = "asset-related-item";
    block.appendChild(createDataPageLink(item.rel));

    const meta = document.createElement("div");
    meta.className = "asset-related-meta";
    meta.textContent = `${assetUiText("materialJson", { name: item.name })} / ${assetUiText("openInDataPage")}`;
    block.appendChild(meta);
    return block;
  }

  function renderTextureRelationItem(item) {
    const block = document.createElement("div");
    block.className = "asset-related-item";

    if (item.rel && ASSET_STATE.entryByRel.has(item.rel)) {
      block.appendChild(createAssetSelectLink(item.rel));
    } else if (item.rel) {
      const link = document.createElement("a");
      link.href = assetHref(item.rel);
      link.target = "_blank";
      link.rel = "noopener";
      link.textContent = item.rel;
      block.appendChild(link);
    } else {
      const label = document.createElement("div");
      label.textContent = item.name;
      block.appendChild(label);
    }

    const meta = document.createElement("div");
    meta.className = "asset-related-meta";
      meta.textContent = item.rel
      ? assetUiText("relationTextureResolved", {
          slots: (item.slots && item.slots.length ? item.slots : [item.slot]).join(", "),
          name: item.name,
        })
      : assetUiText("relationTextureUnresolved", {
          slots: (item.slots && item.slots.length ? item.slots : [item.slot]).join(", "),
          name: item.name,
        });
    block.appendChild(meta);
    return block;
  }

  function renderReferenceRelationItem(item) {
    const block = document.createElement("div");
    block.className = "asset-related-item";

    if (item.kind === "model" && item.rel && ASSET_STATE.entryByRel.has(item.rel)) {
      block.appendChild(createAssetSelectLink(item.rel));
    } else if (item.kind === "material" && item.rel) {
      block.appendChild(createDataPageLink(item.rel));
    } else if (item.rel) {
      const link = document.createElement("a");
      link.href = assetHref(item.rel);
      link.target = "_blank";
      link.rel = "noopener";
      link.textContent = item.rel;
      block.appendChild(link);
    } else {
      const label = document.createElement("div");
      label.textContent = item.name || "(unknown)";
      block.appendChild(label);
    }

    const meta = document.createElement("div");
    meta.className = "asset-related-meta";
    if (item.kind === "material") {
      meta.textContent = assetUiText("relationMaterial", {
        slots: (item.slots && item.slots.length ? item.slots : [item.slot]).join(", "),
      });
    } else {
      meta.textContent = assetUiText("relationModel");
    }
    block.appendChild(meta);
    return block;
  }

  function createAssetSelectLink(rel) {
    const entry = ASSET_STATE.entryByRel.get(rel);
    const link = document.createElement("a");
    link.href = "#assets";
    link.textContent = rel;
    link.addEventListener("click", (ev) => {
      ev.preventDefault();
      if (!entry) return;
      selectAsset(entry, { scrollIntoView: true, variantRel: rel });
    });
    return link;
  }

  function clearImagePreviewRequest() {
    ASSET_STATE.imagePreviewRequest += 1;
    if (ASSET_STATE.imageObjectUrl) URL.revokeObjectURL(ASSET_STATE.imageObjectUrl);
    ASSET_STATE.imageObjectUrl = "";
  }

  function resetAssetPreviewSurface() {
    clearImagePreviewRequest();
    const img = $("#asset-preview-image");
    const video = $("#asset-preview-video");
    const canvas = $("#asset-model-canvas");
    const placeholder = $("#asset-preview-placeholder");
    const note = $("#asset-preview-note");
    const modelWrap = $("#asset-model-stats-wrap");
    const bgControls = $("#asset-preview-bg-controls");
    const stage = $("#asset-preview-stage");

    ASSET_STATE.viewer.model = null;
    if (img) {
      img.onload = null;
      img.onerror = null;
      img.removeAttribute("src");
      img.hidden = true;
    }
    if (video) {
      video.onloadedmetadata = null;
      video.onerror = null;
      video.pause();
      video.removeAttribute("src");
      video.load();
      video.hidden = true;
    }
    if (canvas) canvas.hidden = true;
    if (bgControls) bgControls.hidden = true;
    if (stage) stage.classList.remove("has-preview-bg");
    if (placeholder) {
      placeholder.hidden = true;
      placeholder.textContent = assetUiText("previewPlaceholder");
    }
    if (note) {
      note.hidden = true;
      note.textContent = "";
    }
    if (modelWrap) modelWrap.hidden = true;
    $("#asset-model-stats").replaceChildren();
  }

  async function renderImagePreview(entry) {
    clearImagePreviewRequest();
    const request = ASSET_STATE.imagePreviewRequest;
    const img = $("#asset-preview-image");
    const canvas = $("#asset-model-canvas");
    const placeholder = $("#asset-preview-placeholder");
    const note = $("#asset-preview-note");
    const modelWrap = $("#asset-model-stats-wrap");

    ASSET_STATE.viewer.model = null;
    modelWrap.hidden = true;
    $("#asset-model-stats").replaceChildren();

    canvas.hidden = true;
    img.hidden = false;
    placeholder.hidden = true;
    note.hidden = false;
    note.textContent = assetUiText("loadingImagePreview");

    img.onload = () => {
      note.textContent = assetUiText("imagePixels", {
        width: img.naturalWidth.toLocaleString(),
        height: img.naturalHeight.toLocaleString(),
      });
    };
    img.onerror = () => {
      img.hidden = true;
      placeholder.hidden = false;
      placeholder.textContent = assetUiText("imagePreviewUnavailable");
      note.textContent = assetUiText("rawLinkAvailable");
    };
    img.alt = entry.name;
    if (!ASSET_STATE.imageIgnoreAlpha || entry.ext !== "png") {
      img.src = assetHref(entry.rel);
      return;
    }
    img.hidden = true;
    try {
      const response = await fetch(assetHref(entry.rel));
      if (!response.ok) throw new Error(`Image HTTP ${response.status}`);
      const png = await decodePng(new Uint8Array(await response.arrayBuffer()));
      // Change alpha before any browser bitmap conversion can discard hidden RGB.
      for (let i = 3; i < png.data.length; i += 4) png.data[i] = 255;
      const blob = await encodePng(png.width, png.height, png.data);
      if (request !== ASSET_STATE.imagePreviewRequest) return;
      ASSET_STATE.imageObjectUrl = URL.createObjectURL(blob);
      img.src = ASSET_STATE.imageObjectUrl;
      img.hidden = false;
    } catch (error) {
      if (request !== ASSET_STATE.imagePreviewRequest) return;
      img.onerror();
      console.warn("RGB image preview failed", error);
    }
  }

  function renderVideoPreview(entry) {
    const video = $("#asset-preview-video");
    const placeholder = $("#asset-preview-placeholder");
    const note = $("#asset-preview-note");
    if (!video) {
      renderFilePreview(entry);
      return;
    }

    video.hidden = false;
    placeholder.hidden = true;
    note.hidden = false;
    note.textContent = assetUiText("loadingVideoPreview");

    video.onloadedmetadata = () => {
      note.textContent = Number.isFinite(video.duration)
        ? assetUiText("videoDuration", { duration: formatDuration(video.duration) })
        : formatBytes(entry.size);
    };
    video.onerror = () => {
      video.hidden = true;
      placeholder.hidden = false;
      placeholder.textContent = assetUiText("videoPreviewUnavailable");
      note.textContent = assetUiText("rawLinkAvailable");
    };
    video.src = assetHref(entry.rel);
    video.load();
  }

  function renderFilePreview(entry) {
    const placeholder = $("#asset-preview-placeholder");
    const note = $("#asset-preview-note");
    placeholder.hidden = false;
    placeholder.textContent = assetUiText("filePreviewUnavailable");
    note.hidden = false;
    note.textContent = entry?.rel ? assetUiText("rawLinkAvailable") : "";
  }

  const MODEL_CACHE_LIMIT = 8;
  const VIEWER_FOV_TAN = Math.tan((35 * Math.PI) / 360);
  const CANVAS_TRIANGLE_LIMIT = 60000;

  function rememberCached(cache, key, value) {
    cache.delete(key);
    cache.set(key, value);
    while (cache.size > MODEL_CACHE_LIMIT) cache.delete(cache.keys().next().value);
    return value;
  }

  async function loadObjModel(rel) {
    const cached = ASSET_STATE.modelCache.get(rel);
    if (cached) return rememberCached(ASSET_STATE.modelCache, rel, cached);

    const res = await fetch(assetHref(rel));
    if (!res.ok) throw new Error(`OBJ HTTP ${res.status}`);
    const model = parseObj(await res.text());
    await ensureAssetRelations();
    bindObjMaterials(model, ASSET_STATE.relations[rel] || {});
    placeVlbCone(model);
    return rememberCached(ASSET_STATE.modelCache, rel, model);
  }

  function resolveReviewModelFile(activeVariant) {
    if (!activeVariant) return null;
    if (activeVariant.ext === "obj") return activeVariant;
    if (activeVariant.previewRel) {
      return ASSET_STATE.rawEntryByRel.get(activeVariant.previewRel) || null;
    }
    return null;
  }

  function renderModelStatGrid(stats) {
    const wrap = $("#asset-model-stats");
    const fragment = document.createDocumentFragment();
    for (const [label, value] of stats) {
      const block = document.createElement("div");
      block.className = "asset-model-stat";

      const statLabel = document.createElement("div");
      statLabel.className = "asset-model-stat-label";
      statLabel.textContent = label;
      block.appendChild(statLabel);

      const statValue = document.createElement("div");
      statValue.className = "asset-model-stat-value";
      statValue.textContent = value;
      block.appendChild(statValue);

      fragment.appendChild(block);
    }

    wrap.replaceChildren(fragment);
  }

  function meshModelStats(model) {
    return [
      [assetUiText("vertices"), (model.triangleCount ? model.vertexCount : (model.sourceVertexCount ?? model.vertexCount)).toLocaleString()],
      [assetUiText("faces"), model.faceCount.toLocaleString()],
      [assetUiText("triangles"), model.triangleCount.toLocaleString()],
      [assetUiText("objectsGroups"), model.objectCount.toLocaleString()],
    ];
  }

  function fbxSummaryStats(summary) {
    const stats = [
      [assetUiText("fbxFormat"), summary.format || assetUiText("none")],
      [assetUiText("fbxVersion"), summary.version ? String(summary.version) : assetUiText("none")],
      [assetUiText("fbxNodes"), Number(summary.nodeCount || 0).toLocaleString()],
      [assetUiText("fbxModels"), Number(summary.counts?.Model || 0).toLocaleString()],
      [assetUiText("fbxGeometries"), Number(summary.counts?.Geometry || 0).toLocaleString()],
      [assetUiText("fbxMaterials"), Number(summary.counts?.Material || 0).toLocaleString()],
      [assetUiText("fbxTextures"), Number(summary.counts?.Texture || 0).toLocaleString()],
      [assetUiText("fbxAnimations"), Number(summary.counts?.AnimationStack || 0).toLocaleString()],
    ];
    if (summary.sampleNames && summary.sampleNames.length) {
      stats.push([assetUiText("fbxSampleNames"), summary.sampleNames.join(", ")]);
    }
    return stats;
  }

  function renderModelStats(activeVariant, { model = null, reviewVariant = null, summary = null } = {}) {
    const stats = [];
    if (activeVariant?.ext === "fbx") {
      stats.push([assetUiText("factSelectedRawFile"), activeVariant.rel]);
      if (activeVariant.lod !== null) stats.push([assetUiText("factLod"), String(activeVariant.lod)]);
    } else {
      stats.push([
        assetUiText("selectedLod"),
        activeVariant && activeVariant.lod !== null ? `LOD ${activeVariant.lod}` : activeVariant?.name || assetUiText("none"),
      ]);
    }
    if (reviewVariant && reviewVariant.rel !== activeVariant?.rel) {
      stats.push([assetUiText("factPreviewProxy"), reviewVariant.rel]);
    }
    if (model && !model.triangleCount) stats.push([assetUiText("geometry"), assetUiText("emptyModelTag")]);
    if (model) stats.push(...meshModelStats(model));
    if (summary) stats.push(...fbxSummaryStats(summary));
    renderModelStatGrid(stats);
  }

  // ---- Animation playback -------------------------------------------------
  // serve.py decodes one AnimationClip's ACL buffer on demand
  // (scripts/webui/assets/animation_clips.py). Each track names a Transform
  // by the CRC32 of its path below the Animator root; the viewer matches
  // that against the FBX node chain and re-poses the mesh per frame.
  const CRC32_TABLE = (() => {
    const table = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1;
      table[n] = c >>> 0;
    }
    return table;
  })();

  function crc32Utf8(text) {
    let crc = 0xFFFFFFFF;
    for (const byte of new TextEncoder().encode(text)) crc = CRC32_TABLE[(crc ^ byte) & 0xFF] ^ (crc >>> 8);
    return (crc ^ 0xFFFFFFFF) >>> 0;
  }

  function parseAnimationClip(buffer) {
    const view = new DataView(buffer);
    const size = view.getUint32(0, true);
    const header = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, size)));
    const data = new Float32Array(buffer, 4 + size, header.stride * header.frames);
    return { ...header, data };
  }

  // Unity paths are relative to the Animator object. The FBX may wrap that
  // object in extra parents, so try every number of dropped leading names and
  // keep the one that binds the most tracks.
  function bindAnimationClip(clip, rig) {
    const byId = new Map(rig.nodes.map((node) => [node.id, node]));
    const chains = rig.nodes.map((node) => {
      const names = [];
      for (let current = node, depth = 0; current && depth < 256; depth += 1) {
        names.unshift(current.name);
        current = current.parent === null ? null : byId.get(current.parent);
      }
      return { id: node.id, names };
    });
    const wanted = new Map(clip.tracks.map((track, index) => [track.path >>> 0, index]));
    let best = [];
    const maxDepth = Math.max(0, ...chains.map((chain) => chain.names.length));
    for (let drop = 0; drop < Math.min(maxDepth, 6); drop += 1) {
      const bindings = [];
      for (const { id, names } of chains) {
        if (names.length <= drop) continue;
        const index = wanted.get(crc32Utf8(names.slice(drop).join("/")));
        if (index !== undefined) bindings.push({ id, track: index, mask: clip.tracks[index].mask ?? 7 });
      }
      if (bindings.length > best.length) best = bindings;
    }
    return best;
  }

  function unityQvvToFbxLocal(t, q, s) {
    const tx = -t[0], ty = t[1], tz = t[2];
    const qx = q[0], qy = -q[1], qz = -q[2], qw = q[3];
    const xx = qx * qx, yy = qy * qy, zz = qz * qz;
    const xy = qx * qy, xz = qx * qz, yz = qy * qz;
    const wx = qw * qx, wy = qw * qy, wz = qw * qz;
    return [
      s[0] * (1 - 2 * (yy + zz)), s[0] * 2 * (xy + wz), s[0] * 2 * (xz - wy), 0,
      s[1] * 2 * (xy - wz), s[1] * (1 - 2 * (xx + zz)), s[1] * 2 * (yz + wx), 0,
      s[2] * 2 * (xz + wy), s[2] * 2 * (yz - wx), s[2] * (1 - 2 * (xx + yy)), 0,
      tx, ty, tz, 1,
    ];
  }

  function sampleClipChannel(clip, channel, width, i0, i1, a) {
    if (channel.const) return channel.const;
    const out = new Array(width);
    const p = i0 * clip.stride + channel.at, q = i1 * clip.stride + channel.at;
    for (let k = 0; k < width; k++) out[k] = clip.data[p + k] * (1 - a) + clip.data[q + k] * a;
    if (width === 4) {
      // Linear blend of neighbouring samples; renormalise like nlerp.
      let dot = 0;
      for (let k = 0; k < 4; k++) dot += clip.data[p + k] * clip.data[q + k];
      if (dot < 0) for (let k = 0; k < 4; k++) out[k] = clip.data[p + k] * (1 - a) - clip.data[q + k] * a;
      const length = Math.hypot(...out) || 1;
      for (let k = 0; k < 4; k++) out[k] /= length;
    }
    return out;
  }

  // Mirrors fbx_binary.extract_fbx_posed_scene's ACL override: bound
  // channels come from the clip, unbound ones from the rest local.
  function animationLocals(animation, time) {
    const { clip, bindings, rig } = animation;
    const position = Math.max(0, time) * (clip.sampleRate || 30);
    const i0 = Math.min(clip.frames - 1, Math.floor(position));
    const i1 = Math.min(clip.frames - 1, i0 + 1);
    const a = Math.min(1, position - i0);
    const locals = new Map();
    for (const { id, track, mask } of bindings) {
      const entry = clip.tracks[track];
      const rest = rig.restLocal(id);
      const restScale = [0, 4, 8].map((o) => Math.hypot(rest[o], rest[o + 1], rest[o + 2]));
      const t = mask & 1 ? sampleClipChannel(clip, entry.t, 3, i0, i1, a) : [-rest[12], rest[13], rest[14]];
      const s = mask & 4 ? sampleClipChannel(clip, entry.s, 3, i0, i1, a) : restScale;
      if (mask & 2) {
        locals.set(id, unityQvvToFbxLocal(t, sampleClipChannel(clip, entry.r, 4, i0, i1, a), s));
      } else {
        const local = Array.from(rest);
        for (let column = 0; column < 3; column++) {
          const ratio = s[column] / Math.max(1e-8, restScale[column]);
          for (let k = 0; k < 3; k++) local[column * 4 + k] *= ratio;
        }
        local[12] = -t[0];
        local[13] = t[1];
        local[14] = t[2];
        locals.set(id, local);
      }
    }
    return locals;
  }

  function animationSearchSeed(rel) {
    const stem = String(rel || "").split("/").pop().replace(/_p[\da-f]{16}\.fbx$/i, "").replace(/\.fbx$/i, "");
    const character = stem.match(/^chr_\d+_([a-z0-9]+?)(?:_(?:ui|post)model)?$/i);
    if (character) return character[1];
    return stem.replace(/_(?:lod\d+|postmodel|uimodel)$/i, "");
  }

  function stopModelAnimation() {
    const animation = ASSET_STATE.viewer.animation;
    if (animation?.frame) cancelAnimationFrame(animation.frame);
    if (animation) animation.frame = 0;
  }

  function renderModelAnimationPanel(model, rel) {
    stopModelAnimation();
    ASSET_STATE.viewer.animation = null;
    let wrap = document.getElementById("asset-animation-wrap");
    if (!wrap) {
      wrap = document.createElement("div");
      wrap.id = "asset-animation-wrap";
      wrap.className = "asset-preview-variants";
      $("#asset-objects-wrap").after(wrap);
    }
    wrap.replaceChildren();
    wrap.hidden = !model?.rig || !/^https?:$/.test(location.protocol);
    if (wrap.hidden) return;
    // Humanoid clips move the body through the Animator's Avatar; the server
    // retargets the muscles when it knows which Animator the model came from.
    const animatorId = /^Unity\/Animator\/.*_p([0-9A-F]{16})\.fbx$/i.exec(rel || "")?.[1] || "";
    const animatorParam = animatorId ? `&model=${animatorId}` : "";
    const label = document.createElement("div");
    label.className = "asset-subhead";
    label.textContent = assetUiText("animationLabel");
    const search = document.createElement("input");
    search.type = "search";
    search.placeholder = assetUiText("animationSearch");
    search.value = animationSearchSeed(rel);
    search.style.cssText = "width:100%;box-sizing:border-box;margin:4px 0";
    const select = document.createElement("select");
    select.style.cssText = "width:100%;box-sizing:border-box";
    const controls = document.createElement("div");
    controls.style.cssText = "display:flex;gap:6px;align-items:center;margin-top:4px";
    const play = document.createElement("button");
    play.type = "button";
    play.className = "asset-variant-chip";
    play.textContent = assetUiText("animationPause");
    play.disabled = true;
    const slider = document.createElement("input");
    slider.type = "range";
    slider.min = "0";
    slider.max = "1000";
    slider.value = "0";
    slider.disabled = true;
    slider.style.flex = "1";
    const center = document.createElement("button");
    center.type = "button";
    center.className = "asset-variant-chip";
    center.textContent = assetUiText("animationCenter");
    center.title = assetUiText("animationCenterTitle");
    controls.append(play, slider, center);
    const status = document.createElement("div");
    status.className = "asset-note";
    status.style.cssText = "font-size:12px;opacity:.8;margin-top:4px";
    wrap.append(label, search, select, controls, status);

    let animation = null;
    // The orbit stays where it is during playback; clips (cutscene ones in
    // particular) can carry the body away from the bind pose's frame, and
    // the Center button moves the orbit onto the current posed bounds.
    model.restCenter ||= model.center.slice();
    const recenter = () => {
      const target = animation ? model.posedCenter : null;
      model.center = (target || model.restCenter).slice();
      queueModelRender();
    };
    center.addEventListener("click", recenter);
    const apply = (time) => {
      if (!animation) return;
      model.rig.pose(animationLocals(animation, time));
      queueModelRender();
    };
    const tick = (now) => {
      if (!animation || ASSET_STATE.viewer.model !== model || !wrap.isConnected) return stopModelAnimation();
      const duration = Math.max(1e-3, animation.duration);
      const elapsed = (now - animation.startedAt) / 1000;
      // The viewer loops every clip; m_LoopTime only says whether the game does.
      animation.time = elapsed % duration;
      slider.value = String(Math.round(animation.time / duration * 1000));
      apply(animation.time);
      animation.frame = requestAnimationFrame(tick);
    };
    const setPlaying = (playing) => {
      if (!animation) return;
      stopModelAnimation();
      animation.playing = playing;
      play.textContent = assetUiText(playing ? "animationPause" : "animationPlay");
      if (playing) {
        animation.startedAt = performance.now() - animation.time * 1000;
        animation.frame = requestAnimationFrame(tick);
      }
    };
    play.addEventListener("click", () => setPlaying(!animation?.playing));
    slider.addEventListener("input", () => {
      if (!animation) return;
      setPlaying(false);
      animation.time = Number(slider.value) / 1000 * animation.duration;
      apply(animation.time);
    });

    // The Animator's controller lists the clips its states play; they lead
    // the list, above the free name search. A null serialized controller
    // takes the one its entity template assigns at spawn (binding
    // "template"); Timeline-driven models have neither and show only the
    // search, with the server's reason when a template names the prefab.
    const controllerRequest = animatorId
      ? fetch(`/api/animation/controller?model=${animatorId}`)
        .then((response) => (response.ok ? response.json() : null))
        .catch(() => null)
      : Promise.resolve(null);
    const controllerGroup = (controller) => {
      if (!controller?.controller || !controller.states?.length) return null;
      const group = document.createElement("optgroup");
      group.label = controller.override ? `${controller.override} → ${controller.controller}` : controller.controller;
      if (controller.binding === "template") {
        group.label += ` (${assetUiText("animationTemplateBinding", { templates: (controller.templates || []).join(", ") })})`;
      }
      for (const state of controller.states) {
        const stateName = state.state.startsWith(`${state.layer}.`) ? state.state.slice(state.layer.length + 1) : state.state;
        const prefix = state.layerIndex ? `${state.layer} / ${stateName}` : stateName;
        const mark = state.default ? ` (${assetUiText("animationDefaultState")})` : "";
        for (const pathId of state.clips) {
          group.append(new Option(`${prefix}${mark} ▸ ${controller.clips[pathId] || pathId}`, pathId));
        }
      }
      return group.children.length ? group : null;
    };
    let searchToken = 0;
    const runSearch = async () => {
      const token = ++searchToken;
      try {
        const [response, controller] = await Promise.all([
          fetch(`/api/animation/search?q=${encodeURIComponent(search.value)}&limit=500`), controllerRequest,
        ]);
        const payload = await response.json();
        if (token !== searchToken) return;
        if (!response.ok) throw new Error(payload.error || response.statusText);
        const previous = select.value;
        select.replaceChildren(new Option(assetUiText("animationNone"), ""));
        const states = controllerGroup(controller);
        if (states) select.append(states);
        const found = document.createElement("optgroup");
        found.label = assetUiText("animationSearchGroup");
        for (const clip of payload.clips || []) found.append(new Option(clip.name, clip.pathId));
        if (found.children.length) select.append(found);
        if (previous && [...select.options].some((option) => option.value === previous)) select.value = previous;
        const count = (payload.clips || []).length;
        status.textContent = states
          ? assetUiText("animationControllerResults", { name: states.label, states: controller.states.length, count })
          : controller?.runtimeReason
            ? `${assetUiText("animationResults", { count })} · ${assetUiText("animationTemplateUnbound", { reason: controller.runtimeReason })}`
            : assetUiText("animationResults", { count });
      } catch (error) {
        if (token === searchToken) status.textContent = assetUiText("animationUnavailable", { reason: error.message });
      }
    };
    let searchTimer = 0;
    search.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(runSearch, 250);
    });
    let loadToken = 0;
    select.addEventListener("change", async () => {
      const token = ++loadToken;
      stopModelAnimation();
      animation = null;
      ASSET_STATE.viewer.animation = null;
      play.disabled = slider.disabled = true;
      model.rig.pose(new Map());
      model.center = model.restCenter.slice();
      queueModelRender();
      if (!select.value) return;
      const name = select.selectedOptions[0]?.textContent || select.value;
      status.textContent = assetUiText("animationLoading");
      try {
        const response = await fetch(`/api/animation/clip?id=${encodeURIComponent(select.value)}${animatorParam}`);
        if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || response.statusText);
        const clip = parseAnimationClip(await response.arrayBuffer());
        if (token !== loadToken || ASSET_STATE.viewer.model !== model) return;
        const bindings = bindAnimationClip(clip, model.rig);
        if (!bindings.length) {
          status.textContent = assetUiText("animationNoMatch", { name });
          return;
        }
        status.textContent = assetUiText("animationCoverage", {
          name, matched: bindings.length, tracks: clip.tracks.length, frames: clip.frames, rate: clip.sampleRate,
        });
        animation = { clip, bindings, rig: model.rig, time: 0, playing: false, frame: 0,
          duration: Math.max(clip.duration || 0, (clip.frames - 1) / (clip.sampleRate || 30)) };
        ASSET_STATE.viewer.animation = animation;
        play.disabled = slider.disabled = false;
        setPlaying(true);
      } catch (error) {
        if (token === loadToken) status.textContent = assetUiText("animationUnavailable", { reason: error.message });
      }
    });
    runSearch();
  }

  function showViewerModel(model, rel = "") {
    const viewer = ASSET_STATE.viewer;
    // Open character turntables facing the viewer. Keep manual camera changes
    // across assets and variants until the user resets the view.
    viewer.defaults = /(?:^|\/)chr_\d+_.+_(?:ui|post)model(?:_p[\da-f]{16})?\.fbx$/i.test(rel)
      ? CHARACTER_DEFAULTS : facingViewerDefaults(model, VIEWER_DEFAULTS);
    if (!viewer.cameraMoved) Object.assign(viewer, viewer.defaults);
    viewer.model = model;
    renderModelObjectToggles(model);
    renderModelAnimationPanel(model, rel || ASSET_STATE.selectedRel || "");
    queueModelRender();
  }

  // Flat cards (UI posters, effect quads) are single-sided and back-face
  // culled, so the default orbit can open on their invisible back. When the
  // default-visible triangles are nearly coplanar and face away from the
  // default view, open from the mirrored side instead.
  function facingViewerDefaults(model, defaults) {
    const positions = model?.positions;
    const indices = model?.indices;
    if (!positions || !indices || !model.groups) return defaults;
    let nx = 0, ny = 0, nz = 0, total = 0;
    for (const group of model.groups) {
      const object = model.objects?.[group.object];
      if (object && object.defaultVisible === false) continue;
      const end = Math.min(indices.length, group.start + group.count);
      for (let i = group.start; i + 2 < end; i += 3) {
        const a = indices[i] * 3, b = indices[i + 1] * 3, c = indices[i + 2] * 3;
        const ux = positions[b] - positions[a], uy = positions[b + 1] - positions[a + 1], uz = positions[b + 2] - positions[a + 2];
        const vx = positions[c] - positions[a], vy = positions[c + 1] - positions[a + 1], vz = positions[c + 2] - positions[a + 2];
        const cx = uy * vz - uz * vy, cy = uz * vx - ux * vz, cz = ux * vy - uy * vx;
        nx += cx; ny += cy; nz += cz;
        total += Math.hypot(cx, cy, cz);
      }
    }
    if (!(total > 0) || Math.hypot(nx, ny, nz) < 0.95 * total) return defaults;
    const facing = (view) => {
      const rotation = viewerRotation(view);
      return rotation[2] * nx + rotation[5] * ny + rotation[8] * nz;
    };
    if (facing(defaults) >= 0) return defaults;
    const candidates = [
      { ...defaults, rotationY: defaults.rotationY + Math.PI },
      { ...defaults, rotationX: -defaults.rotationX },
      { ...defaults, rotationX: -defaults.rotationX, rotationY: defaults.rotationY + Math.PI },
    ];
    return candidates.reduce((best, view) => (facing(view) > facing(best) ? view : best), candidates[0]);
  }

  // One switch per FBX mesh object, grouped by LOD. The LOD chips pick which
  // level draws without touching the switches; effects and shadow proxies
  // start off.
  function renderModelObjectToggles(model) {
    const wrap = $("#asset-objects-wrap");
    const list = $("#asset-objects");
    const objects = model?.objects || [];
    list.replaceChildren();
    wrap.hidden = objects.length < 2;
    if (wrap.hidden) return;
    $("#asset-objects-label").textContent = assetUiText("modelObjects", { count: objects.length });
    fillModelObjectList(model, list, queueModelRender, true);
  }

  function fillModelObjectList(model, list, redraw, showLodChips) {
    const objects = model.objects;
    const lods = model.lods || [];
    const sections = new Map();
    const lodChips = [];
    const syncLods = () => {
      for (const [lod, chip] of lodChips) chip.classList.toggle("is-active", lod === model.lod);
      for (const [lod, section] of sections) section.classList.toggle("is-inactive", lod !== null && (model.lod === "best"
        ? !objects.some((object) => object.lod === lod && object.bestLod === lod) : lod !== model.lod));
    };
    if (showLodChips && lods.length > 1) {
      const bar = document.createElement("div");
      bar.className = "asset-variant-list asset-lod-list";
      for (const lod of model.mixedLods ? ["best", ...lods] : lods) {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "asset-variant-chip";
        chip.textContent = lod === "best" ? assetUiText("modelLodBest") : assetUiText("modelLod", { lod });
        chip.addEventListener("click", () => {
          model.lod = lod;
          syncLods();
          redraw();
        });
        lodChips.push([lod, chip]);
        bar.append(chip);
      }
      list.append(bar);
    }
    const ordered = [...objects].sort((a, b) => (a.lod ?? -1) - (b.lod ?? -1));
    for (const object of ordered) {
      object.visible = object.defaultVisible;
      const lod = lods.length ? object.lod : null;
      if (!sections.has(lod)) {
        const section = document.createElement("div");
        section.className = "asset-object-section";
        if (lods.length) {
          const head = document.createElement("div");
          head.className = "asset-object-section-head";
          head.textContent = lod === null ? assetUiText("modelLodShared") : assetUiText("modelLod", { lod });
          section.append(head);
        }
        const grid = document.createElement("div");
        grid.className = "asset-object-grid";
        section.append(grid);
        sections.set(lod, section);
        list.append(section);
      }
      const label = document.createElement("label");
      label.className = "asset-object-toggle";
      const input = document.createElement("input");
      input.type = "checkbox";
      input.checked = object.visible !== false;
      input.addEventListener("change", () => {
        object.visible = input.checked;
        redraw();
      });
      const name = document.createElement("span");
      name.textContent = object.name;
      name.title = object.name;
      label.append(input, name);
      if (object.kind || object.prefabHidden) {
        const tag = document.createElement("em");
        tag.className = "asset-object-tag";
        tag.textContent = assetUiText(object.prefabHidden ? "modelObjectPrefabOff"
          : object.kind === "vfx" ? "modelObjectVfx" : object.kind === "shadow" ? "modelObjectShadowProxy" : "modelObjectShadow");
        label.append(tag);
      }
      sections.get(lod).lastChild.append(label);
    }
    syncLods();
    return syncLods;
  }

  async function renderCollisionAssemblyPreview(assembly) {
    return renderDecodedObjPreview(assembly, "collisionPrefabBoundary", "collisionPrefabUnavailable");
  }

  async function renderDecodedObjPreview(assembly, boundaryKey, errorKey) {
    const token = ++ASSET_STATE.detailToken;
    const note = $("#asset-preview-note");
    note.textContent = assetUiText("loadingObjPreview");
    try {
      const model = await loadObjModel(assembly.rel);
      if (token !== ASSET_STATE.detailToken) return;
      $("#asset-model-canvas").hidden = false;
      $("#asset-preview-placeholder").hidden = true;
      $("#asset-model-stats-wrap").hidden = false;
      renderModelStatGrid(meshModelStats(model));
      showViewerModel(model);
      note.textContent = assetUiText(boundaryKey);
    } catch (error) {
      if (token === ASSET_STATE.detailToken) {
        note.textContent = assetUiText(errorKey, { reason: String(error.message || error) });
      }
    }
  }

  async function verifiedStoredBytes(asset) {
    if (!/^(StoredRender|StoredUV)\/[^/\\]+$/.test(asset.rel) || !/^[a-f0-9]{64}$/.test(asset.sha256)) throw new Error("Invalid stored artifact descriptor");
    const response = await fetch(assetHref(asset.rel));
    if (!response.ok) throw new Error(`Stored artifact HTTP ${response.status}`);
    const bytes = await response.arrayBuffer();
    const digest = [...new Uint8Array(await crypto.subtle.digest("SHA-256", bytes))].map((n) => n.toString(16).padStart(2, "0")).join("");
    if (digest !== asset.sha256) throw new Error("Stored artifact hash differs");
    return bytes;
  }

  function storedTextureInspection(model, asset, texture, slot, channel) {
    if (!asset.hasUV0 || texture.uvSet !== (asset.uvSet ?? 0) || !Number.isInteger(slot) || slot < 0 || slot >= asset.submeshCount ||
        !Number.isInteger(channel) || channel < 0 || channel > 4) throw new Error("Stored UV/material slot unavailable");
    const scale = [texture.scale.x, texture.scale.y], offset = [texture.offset.x, texture.offset.y];
    if (![...scale, ...offset].every(Number.isFinite)) throw new Error("Stored UV transform is non-finite");
    const sampler = texture.target.preview.sampler;
    if (![sampler.m_WrapU, sampler.m_WrapV].every((v) => Number.isInteger(v) && v >= 0 && v <= 3) ||
        ![0, 1, 2].includes(sampler.m_FilterMode)) throw new Error("Stored texture sampler unsupported");
    let found = false;
    const groups = model.groups.map((group) => {
      const match = group.name.match(/_submesh_(\d+)$/);
      if (!match || Number(match[1]) >= asset.submeshCount) throw new Error("Stored OBJ submesh census differs");
      const selected = Number(match[1]) === slot;
      if (selected && (!model.uvs || group.hasUvs === false)) throw new Error("Stored submesh has no complete projected UV coordinates");
      found ||= selected;
      return {...group,material:"",textureRel:"",blend:null,inspection:selected ? {scale,offset,channel,sampler} : null};
    });
    if (!found) throw new Error("Stored material slot has no drawable submesh");
    return {...model,groups}; // Immutable cache geometry; inspection never leaks to a neutral view.
  }

  async function storedInspectionTexture(state, descriptor) {
    const sampler = descriptor.sampler;
    const key = `inspection:${descriptor.sha256}:${sampler.m_WrapU}:${sampler.m_WrapV}:${sampler.m_FilterMode}`;
    if (state.textures.has(key)) return state.textures.get(key).promise;
    const promise = (async () => {
      const bytes = await verifiedStoredBytes(descriptor);
      const image = await createImageBitmap(new Blob([bytes], {type:"image/png"}),
        {imageOrientation:"flipY",premultiplyAlpha:"none",colorSpaceConversion:"none"});
      try {
        if (state.lost || image.width !== descriptor.width || image.height !== descriptor.height) throw new Error("Stored PNG dimensions/context differ");
        const powerOfTwo = (n) => n > 0 && (n & (n - 1)) === 0;
        if (!state.isWebGl2 && (!powerOfTwo(image.width) || !powerOfTwo(image.height)) &&
            [sampler.m_WrapU,sampler.m_WrapV].some((v) => v === 0 || v === 2)) throw new Error("WebGL1 cannot wrap this stored NPOT image");
        const gl = state.context;
        if (Math.max(image.width,image.height) > gl.getParameter(gl.MAX_TEXTURE_SIZE)) throw new Error("Stored PNG exceeds this WebGL texture limit");
        const texture = gl.createTexture();
        if (!texture) throw new Error("WebGL texture allocation failed");
        gl.bindTexture(gl.TEXTURE_2D, texture);
        const unpack = [gl.UNPACK_COLORSPACE_CONVERSION_WEBGL,gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,gl.UNPACK_FLIP_Y_WEBGL];
        const previous = unpack.map((key) => gl.getParameter(key));
        try {
          gl.pixelStorei(unpack[0],gl.NONE); gl.pixelStorei(unpack[1],false); gl.pixelStorei(unpack[2],false);
          gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,image);
        } catch (e) {gl.deleteTexture(texture);throw e;}
        finally {unpack.forEach((key,i) => gl.pixelStorei(key,previous[i]));}
        const wrap = (v) => [gl.REPEAT,gl.CLAMP_TO_EDGE,gl.MIRRORED_REPEAT,gl.CLAMP_TO_EDGE][v];
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, wrap(sampler.m_WrapU));
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, wrap(sampler.m_WrapV));
        const filter = sampler.m_FilterMode === 0 ? gl.NEAREST : gl.LINEAR;
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, filter); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filter);
        return texture; // Top mip only; no invented mip chain or live sampler override.
      } finally {image.close();}
    })();
    state.textures.set(key,{promise});
    try {return await promise;} catch (e) {state.textures.delete(key);throw e;}
  }

  async function renderStoredTextureInspection(asset, texture, slot, channel) {
    const token = ++ASSET_STATE.detailToken, note = $("#asset-preview-note");
    note.textContent = assetUiText("loadingObjPreview");
    try {
      const projected = await storedUvAsset(asset,texture.uvSet);
      const bytes = await verifiedStoredBytes(projected);
      const model = storedTextureInspection(parseObj(new TextDecoder().decode(bytes)),projected,texture,slot,channel);
      const state = ASSET_STATE.viewer.gl;
      if (!state || ASSET_STATE.modelOnly) throw new Error("Texture inspection requires WebGL with Model only turned off");
      const image = await storedInspectionTexture(state,texture.target.preview);
      if (token !== ASSET_STATE.detailToken) return;
      for (const group of model.groups) if (group.inspection) group.inspection.texture = image;
      $("#asset-model-canvas").hidden = false; $("#asset-preview-placeholder").hidden = true;
      $("#asset-model-stats-wrap").hidden = false; renderModelStatGrid(meshModelStats(model)); showViewerModel(model);
      note.textContent = assetUiText("collisionTextureInspectNote", {property:texture.property,slot,uv:texture.uvSet,channel:["RGB","R","G","B","A"][channel]});
    } catch (e) {
      if (token === ASSET_STATE.detailToken) note.textContent = assetUiText("collisionRendererUnavailable", {reason:String(e.message || e)});
    }
  }

  let storedUvPromise;
  async function storedUvAsset(asset,uvSet) {
    if (uvSet === 0) return asset;
    if (uvSet !== 1 || !asset.hasUV1) throw new Error("Stored UV channel unavailable");
    storedUvPromise ||= fetch("data/assets/mesh_uv/index.json").then((r) => r.ok ? r.json() : null).catch(() => null);
    const payload = await storedUvPromise;
    const target = payload?.schema === "endfield.assets-stored-mesh-uv.v2" && payload.status === "validated" ? payload.bindings?.[asset.rel] : null;
    if (!target || target.originalMeshArtifactSha256 !== asset.sha256 || typeof asset.sourceMeshRawSha256 !== "string" ||
        target.originalMeshRawSha256 !== asset.sourceMeshRawSha256 || payload.originalStoredRenderRoot !== ASSET_STATE.sourceRoots.StoredRender || target.uvSet !== 1 ||
        !/^StoredUV\/[^/\\]+$/.test(target.rel) || !/^webui\/data\/assets\/mesh_uv\/selection-[^/\\]+$/.test(payload.sourceRoot)) throw new Error("No matching admitted UV1 projection");
    ASSET_STATE.sourceRoots.StoredUV = payload.sourceRoot;
    return target;
  }

  async function renderModelPreview(entry) {
    const img = $("#asset-preview-image");
    const canvas = $("#asset-model-canvas");
    const placeholder = $("#asset-preview-placeholder");
    const note = $("#asset-preview-note");
    const modelWrap = $("#asset-model-stats-wrap");
    const activeVariant = getActiveModelFile(entry);

    img.hidden = true;
    canvas.hidden = true;
    placeholder.hidden = true;
    note.hidden = false;
    note.textContent = assetUiText("previewPlaceholder");
    modelWrap.hidden = true;
    ASSET_STATE.viewer.model = null;
    renderModelObjectToggles(null);
    $("#asset-model-stats").replaceChildren();

    initModelViewer(canvas);

    const token = ++ASSET_STATE.detailToken;
    const current = () => token === ASSET_STATE.detailToken;
    try {
      if (!activeVariant) throw new Error(assetUiText("noModelFile"));
      const reviewVariant = resolveReviewModelFile(activeVariant);

      // An FBX is drawn from its own geometry first; the paired OBJ proxy
      // only stands in when the FBX carries no readable mesh.
      let fbx = null;
      let fbxError = null;
      if (activeVariant.ext === "fbx") {
        note.textContent = assetUiText("loadingFbxSummary");
        try {
          fbx = await loadFbxAsset(activeVariant.rel);
        } catch (error) {
          fbxError = error;
        }
        if (!current()) return;
        if (fbx?.model && fbx.model.triangleCount) {
          canvas.hidden = false;
          renderModelStats(activeVariant, { model: fbx.model, summary: fbx.summary });
          modelWrap.hidden = false;
          note.textContent = assetUiText("previewingModel", { name: activeVariant.name });
          showViewerModel(fbx.model, activeVariant.rel);
          return;
        }
      }

      if (reviewVariant && reviewVariant.ext === "obj") {
        try {
          canvas.hidden = false;
          note.textContent = assetUiText("loadingObjPreview");
          const model = await loadObjModel(reviewVariant.rel);
          if (!current()) return;

          renderModelStats(activeVariant, { model, reviewVariant, summary: fbx?.summary || null });
          modelWrap.hidden = false;
          note.textContent = reviewVariant.rel === activeVariant.rel
            ? assetUiText("previewingModel", { name: activeVariant.name })
            : assetUiText("previewingModelViaObj", { name: activeVariant.name });
          if (activeVariant.collision) note.textContent = assetUiText("collisionPreviewHint");
          if (!model.triangleCount) {
            canvas.hidden = true;
            placeholder.hidden = false;
            placeholder.textContent = assetUiText("emptyModelTag");
            note.textContent = assetUiText("emptyModelHint");
          }
          showViewerModel(model);
          return;
        } catch (error) {
          if (activeVariant.ext !== "fbx") throw error;
          if (!current()) return;
          ASSET_STATE.viewer.model = null;
          canvas.hidden = true;
        }
      }

      if (fbx) {
        placeholder.hidden = false;
        placeholder.textContent = assetUiText("fbxSummaryPlaceholder");
        renderModelStats(activeVariant, { summary: fbx.summary });
        modelWrap.hidden = false;
        note.textContent = fbx.geometryError
          ? `${assetUiText("fbxSummaryLoaded")} (${fbx.geometryError})`
          : assetUiText("fbxSummaryLoaded");
        return;
      }

      throw fbxError || new Error(assetUiText("objPreviewUnavailable"));
    } catch (error) {
      if (!current()) return;
      canvas.hidden = true;
      placeholder.hidden = false;
      placeholder.textContent = activeVariant?.ext === "fbx"
        ? assetUiText("fbxSummaryUnavailable")
        : assetUiText("objPreviewUnavailable");
      note.textContent = String(error);
      ASSET_STATE.viewer.model = null;
      modelWrap.hidden = true;
    }
  }

  function initModelViewer(canvas, viewer = ASSET_STATE.viewer, redraw = queueModelRender) {
    const camera = viewer.camera || viewer;
    if (viewer.bound) return;
    viewer.canvas = canvas;
    viewer.bound = true;
    viewer.gl = createModelGl(canvas);
    if (viewer.gl) viewer.gl.redraw = redraw;
    if (!viewer.gl) viewer.ctx = canvas.getContext("2d");

    canvas.addEventListener("webglcontextlost", (ev) => {
      ev.preventDefault();
      if (viewer.gl) viewer.gl.lost = true;
    });
    canvas.addEventListener("webglcontextrestored", () => {
      if (viewer.disposed) return;
      viewer.gl = createModelGl(canvas);
      if (viewer.gl) viewer.gl.redraw = redraw;
      redraw();
    });

    canvas.addEventListener("contextmenu", (ev) => ev.preventDefault());
    canvas.addEventListener("pointerdown", (ev) => {
      if (!viewer.model) return;
      viewer.dragging = true;
      viewer.dragMode = ev.button === 2 || ev.button === 1 || ev.shiftKey ? "pan" : "rotate";
      viewer.lastX = ev.clientX;
      viewer.lastY = ev.clientY;
      canvas.setPointerCapture(ev.pointerId);
      ev.preventDefault();
    });

    canvas.addEventListener("pointermove", (ev) => {
      if (!viewer.dragging || !viewer.model) return;
      const dx = ev.clientX - viewer.lastX;
      const dy = ev.clientY - viewer.lastY;
      if (dx || dy) viewer.cameraMoved = true;
      viewer.lastX = ev.clientX;
      viewer.lastY = ev.clientY;
      if (viewer.dragMode === "pan") {
        // One CSS pixel moves the model by the same distance on screen.
        const distance = viewerCameraDistance(viewer.model, canvas.clientWidth / Math.max(1, canvas.clientHeight), camera);
        const worldPerPixel = (2 * VIEWER_FOV_TAN * distance) / Math.max(1, canvas.clientHeight);
        camera.panX += dx * worldPerPixel;
        camera.panY -= dy * worldPerPixel;
      } else {
        camera.rotationY += dx * 0.01;
        camera.rotationX = clamp(camera.rotationX + dy * 0.01, -Math.PI / 2, Math.PI / 2);
      }
      redraw();
    });

    const endDrag = () => {
      viewer.dragging = false;
      viewer.dragMode = "";
    };
    canvas.addEventListener("pointerup", endDrag);
    canvas.addEventListener("pointercancel", endDrag);

    canvas.addEventListener("dblclick", () => {
      if (!viewer.model) return;
      viewer.cameraMoved = false;
      Object.assign(camera, viewer.defaults || VIEWER_DEFAULTS);
      redraw();
    });

    canvas.addEventListener("wheel", (ev) => {
      if (!viewer.model) return;
      ev.preventDefault();
      viewer.cameraMoved = true;
      camera.zoom = clamp(camera.zoom * Math.exp(-ev.deltaY * 0.0015), 0.2, 12);
      redraw();
    }, { passive: false });

    if (typeof ResizeObserver === "function") {
      viewer.observer = new ResizeObserver(redraw);
      viewer.observer.observe(canvas);
    }
  }

  function queueModelRender() {
    const viewer = ASSET_STATE.viewer;
    if (ASSET_STATE.activeView !== "assets") return;
    if (!viewer.model || !viewer.canvas || viewer.renderQueued) return;
    viewer.renderQueued = true;
    requestAnimationFrame(() => {
      viewer.renderQueued = false;
      renderModelCanvas();
    });
  }

  // A comparison owns a shared camera and never reuses mutable
  // meshes, GL resources or selections from the Assets detail pane.
  function createModelPreviewGroup() {
    const controller = new AbortController();
    const { signal } = controller;
    const camera = { ...VIEWER_DEFAULTS };
    const options = { modelOnly: true, modelEmission: false, modelGameShading: true, modelColor: ASSET_STATE.modelColor };
    const viewers = [];
    let frameId = 0;
    let fitSeparately = false;

    function redraw() {
      if (frameId || signal.aborted) return;
      frameId = requestAnimationFrame(() => {
        frameId = 0;
        for (const viewer of viewers) {
          if (!viewer.canvas.clientWidth || !viewer.canvas.clientHeight) continue;
          renderModelCanvas(viewer);
        }
      });
    }

    function fit(separately) {
      fitSeparately = separately;
      const models = viewers.map((viewer) => viewer.model);
      camera.frame = !separately && models.length > 1 ? modelFrame(
        [0, 1, 2].map((axis) => Math.min(...models.map((model) => model.min[axis]))),
        [0, 1, 2].map((axis) => Math.max(...models.map((model) => model.max[axis]))),
      ) : null;
      if (camera.frame) {
        // Both the union box and the two displaced mesh spheres bound the pair.
        const frame = camera.frame;
        const radius = Math.max(...models.map(model => model.fitRadius / model.scale
          + Math.hypot(...model.center.map((value, i) => value - frame.center[i]))));
        frame.fitRadius = Math.min(frame.fitRadius, radius * frame.scale);
      }
      redraw();
    }

    function applyMaterialSource(viewer) {
      const source = viewer.previous && !options.useCurrent ? viewer.previous : ASSET_STATE;
      viewer.materialSource = source;
      if (viewer.fbxRel) {
        bindFbxMaterials(viewer.model, source.relations?.[source === ASSET_STATE ? viewer.fbxRel : source.oldRel], source);
        return;
      }
      if (!viewer.objRel) return;
      if (viewer.originalGroups) {
        viewer.model.groups.forEach((group, i) => Object.assign(group, viewer.originalGroups[i]));
      }
      const rel = source === ASSET_STATE ? viewer.objRel : source.oldRel;
      bindObjMaterials(viewer.model, source.relations?.[rel] || {}, source);
    }

    function useCurrentMaterials(enabled) {
      options.useCurrent = enabled;
      viewers.forEach(applyMaterialSource);
      prepareMaterials();
      redraw();
    }

    async function prepareMaterials() {
      if (options.modelOnly || !viewers.some((viewer) => viewer.gl)) return;
      if (viewers.some(viewer => !viewer.previous || options.useCurrent)) await ensureAssetRelations();
      if (signal.aborted || options.modelOnly) return;
      viewers.forEach(applyMaterialSource);
      redraw();
    }

    function mountControls(host, preferences, deleted) {
      Object.assign(options, { modelOnly: deleted }, preferences);
      const controls = $("#asset-preview-bg-controls").cloneNode(true);
      controls.querySelector("#asset-image-rgb-label").remove();
      const sync = bindPreviewControls(controls, options, (key) => {
        if (key !== "previewBackground") preferences[key] = options[key];
        if (key === "modelOnly") prepareMaterials();
        redraw();
      });
      controls.removeAttribute("id");
      for (const node of controls.querySelectorAll("[id]")) node.id = `updates-${node.id}`;
      for (const label of controls.querySelectorAll("label[for]")) label.htmlFor = `updates-${label.htmlFor}`;
      controls.hidden = false;
      sync();
      host.replaceChildren(controls);
      window.addEventListener("webui:view-changed", () => {
        sync();
        redraw();
      }, { signal });
    }

    async function load(canvas, href, materialRel, expectedSize, parts, previous = null) {
      const res = await fetch(href, { signal });
      if (!res.ok) throw new Error(`Model HTTP ${res.status}`);
      const bytes = await res.arrayBuffer();
      const sizeMismatch = Number.isSafeInteger(expectedSize) && expectedSize !== bytes.byteLength;
      if (sizeMismatch || (previous?.sha256 && await modelSha256(bytes) !== previous.sha256)) {
        const error = new RangeError(sizeMismatch
          ? `Model size mismatch: expected ${expectedSize}, received ${bytes.byteLength}`
          : "Model SHA256 mismatch with the previous export");
        error.code = sizeMismatch ? "MODEL_SIZE_MISMATCH" : "MODEL_HASH_MISMATCH";
        throw error;
      }
      const obj = /\.obj$/i.test(href);
      const fbx = obj ? null : await parseFbxAsset(bytes);
      if (fbx?.geometryError) throw new Error(fbx.geometryError);
      const model = obj ? parseObj(new TextDecoder().decode(bytes)) : fbx.model;
      if (signal.aborted || !model?.triangleCount) return null;
      const viewer = { camera, options, model, defaultLod: model.lod, objRel: obj ? materialRel : "",
        fbxRel: obj ? "" : materialRel, previous: previous?.relations ? previous : null };
      if (previous && obj) {
        viewer.originalGroups = model.groups.map(({ material, blend, textureRel }) => ({ material, blend, textureRel }));
      }
      if (previous) previous.signal = signal;
      if (previous || !obj) {
        applyMaterialSource(viewer);
      }
      initModelViewer(canvas, viewer, redraw);
      if (!viewer.gl && !viewer.ctx) throw new Error("No canvas context");
      viewers.push(viewer);
      fit(fitSeparately);
      prepareMaterials();
      if (parts && model.objects?.length > 1) {
        parts.hidden = false;
        parts.querySelector("summary").textContent = assetUiText("modelObjects", { count: model.objects.length });
        viewer.syncLods = fillModelObjectList(model, parts.querySelector(".asset-object-list"), redraw, false);
      }
      const hasOldAppearance = viewer.previous && viewer.gl && model.groups.some(group => {
        const key = (group.material || "").toLowerCase();
        return materialBaseTextureIndex(viewer.previous).get(key) || materialBlendIndex(viewer.previous).get(key)?.tint;
      });
      return { vertices: model.sourceVertexCount ?? model.vertexCount, faces: model.faceCount,
        lod: model.lod, lods: model.lods || [], hasOldAppearance: Boolean(hasOldAppearance) };
    }

    function selectLod(level) {
      for (const viewer of viewers) {
        viewer.model.lod = level ?? viewer.defaultLod;
        viewer.syncLods?.();
      }
      redraw();
    }

    function dispose() {
      controller.abort();
      cancelAnimationFrame(frameId);
      for (const viewer of viewers) {
        viewer.disposed = true;
        viewer.observer?.disconnect();
        if (viewer.gl) {
          viewer.gl.lost = true;
          viewer.gl.context.getExtension("WEBGL_lose_context")?.loseContext();
        }
      }
      viewers.length = 0;
    }

    return { load, fit, mountControls, selectLod, useCurrentMaterials, dispose, signal };
  }

  function resizeModelCanvas(canvas) {
    const width = Math.max(1, canvas.clientWidth);
    const height = Math.max(1, canvas.clientHeight);
    const dpr = window.devicePixelRatio || 1;
    const pixelWidth = Math.max(1, Math.round(width * dpr));
    const pixelHeight = Math.max(1, Math.round(height * dpr));
    if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
      canvas.width = pixelWidth;
      canvas.height = pixelHeight;
    }
    return { width, height, dpr };
  }

  // Orbit rotation R = Rx * Ry, column-major: columns are the model X, Y, Z axes in view space.
  function viewerRotation(viewer = ASSET_STATE.viewer) {
    const cx = Math.cos(viewer.rotationX);
    const sx = Math.sin(viewer.rotationX);
    const cy = Math.cos(viewer.rotationY);
    const sy = Math.sin(viewer.rotationY);
    return [
      cy, sx * sy, -cx * sy,
      0, cx, sx,
      sy, -sx * cy, cx * cy,
    ];
  }

  function viewerCameraDistance(model, aspect = 1, viewer = ASSET_STATE.viewer) {
    model = viewer.frame || model;
    // Orbit about the center of the fitted sphere so rotating cannot clip
    // the initial selection or cause the camera to pump in and out.
    const radius = Number.isFinite(model.fitRadius) && model.fitRadius > 0 ? model.fitRadius : Math.sqrt(3);
    const halfAngle = Math.atan(VIEWER_FOV_TAN * Math.min(1, Math.max(0.01, aspect)));
    const fitted = radius * 1.08 / Math.sin(halfAngle);
    return fitted / viewer.zoom;
  }

  // Column-major model-view matrix: pan * orbit * fit-to-unit-cube.
  function viewerModelViewMatrix(model, aspect = 1, viewer = ASSET_STATE.viewer) {
    model = viewer.frame || model;
    const r = viewerRotation(viewer);
    const s = model.scale;
    const [mx, my, mz] = model.center;
    const m = new Float32Array(16);
    for (let col = 0; col < 3; col += 1) {
      m[col * 4] = r[col * 3] * s;
      m[col * 4 + 1] = r[col * 3 + 1] * s;
      m[col * 4 + 2] = r[col * 3 + 2] * s;
    }
    for (let row = 0; row < 3; row += 1) {
      m[12 + row] = -(m[row] * mx + m[4 + row] * my + m[8 + row] * mz);
    }
    m[12] += viewer.panX;
    m[13] += viewer.panY;
    m[14] -= viewerCameraDistance(model, aspect, viewer);
    m[15] = 1;
    return m;
  }

  function viewerProjectionMatrix(aspect, distance) {
    const near = Math.max(0.01, distance - 4);
    const far = distance + 4;
    const f = 1 / VIEWER_FOV_TAN;
    const p = new Float32Array(16);
    p[0] = f / aspect;
    p[5] = f;
    p[10] = (far + near) / (near - far);
    p[11] = -1;
    p[14] = (2 * far * near) / (near - far);
    return p;
  }

  function renderModelCanvas(viewer = ASSET_STATE.viewer) {
    const { canvas, gl, model } = viewer;
    if (!canvas || !model || canvas.hidden) return;
    const size = resizeModelCanvas(canvas);
    renderModelAxes(canvas.nextElementSibling, viewer.camera, size.dpr);
    if (gl) {
      gl.materialSource = viewer.materialSource;
      if (!gl.lost) renderModelGl(gl, model, size, viewer.camera, viewer.options);
      return;
    }
    renderModelCanvas2d(model, size, viewer);
  }

  const MODEL_AXES = [
    { label: "X", color: "#e5484d" },
    { label: "Y", color: "#30a46c" },
    { label: "Z", color: "#3e7bfa" },
  ];

  // Corner gizmo: the model's file axes (as stored in the OBJ/FBX) under the current orbit.
  function renderModelAxes(canvas, camera, dpr) {
    if (!canvas?.classList.contains("asset-model-axes")) return;
    const cssSize = canvas.clientWidth || 88;
    const pixels = Math.round(cssSize * dpr);
    if (canvas.width !== pixels || canvas.height !== pixels) {
      canvas.width = pixels;
      canvas.height = pixels;
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssSize, cssSize);
    const r = viewerRotation(camera);
    const half = cssSize / 2;
    const length = half - 14;
    const ink = previewBackgroundLuminance() > 0.55 ? "rgba(0,0,0,0.55)" : "rgba(255,255,255,0.7)";
    const axes = [];
    for (let i = 0; i < 3; i += 1) {
      const [x, y, z] = [r[i * 3], r[i * 3 + 1], r[i * 3 + 2]];
      axes.push({ ...MODEL_AXES[i], x, y, z, sign: 1 });
      axes.push({ ...MODEL_AXES[i], x: -x, y: -y, z: -z, sign: -1 });
    }
    // Painter's order: view-space +z points at the viewer.
    axes.sort((a, b) => a.z - b.z);
    ctx.lineCap = "round";
    ctx.font = "600 11px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillStyle = ink;
    ctx.beginPath();
    ctx.arc(half, half, 2, 0, Math.PI * 2);
    ctx.fill();
    for (const axis of axes) {
      const ex = half + axis.x * length;
      const ey = half - axis.y * length;
      ctx.globalAlpha = axis.sign > 0 ? 0.65 + 0.35 * Math.max(0, axis.z) : 0.35;
      ctx.strokeStyle = axis.color;
      ctx.lineWidth = axis.sign > 0 ? 2.5 : 1.5;
      if (axis.sign < 0) ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(half, half);
      ctx.lineTo(ex, ey);
      ctx.stroke();
      ctx.setLineDash([]);
      if (axis.sign < 0) continue;
      ctx.fillStyle = axis.color;
      ctx.beginPath();
      ctx.arc(ex, ey, 7, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = "#fff";
      ctx.fillText(axis.label, ex, ey + 0.5);
    }
    ctx.globalAlpha = 1;
  }

  const MODEL_VERTEX_SHADER_300 = `#version 300 es
    in vec3 aPosition;
    in vec3 aNormal;
    in vec2 aUv;
    in vec2 aUv1;
    in vec3 aTangent;
    uniform mat4 uModelView;
    uniform mat4 uProjection;
    uniform vec4 uOutline; // width, depth offset, brightness, saturation
    uniform sampler2D uOutlineMask;
    uniform bool uUseOutlineMask;
    uniform vec2 uViewport;
    uniform vec2 uOutlineFx; // VFXCharacterOutline: fade limit, minimum-offset scale
    // CharacterNPR _CHARACTER_FUR (index.py _character_fur), shared with the fragment stage:
    // [on, length, gravity, has direction map], [cutStart, cutEnd, sharpen, edgeFade],
    // [dirEnable, flow, noise jitter, AO], [FurMap_ST.x, ST.z, ST.w, colourEnable], [linear FurColor].
    uniform vec4 uFur[5];
    uniform sampler2D uLayerMaskTex;
    // VFXBaseV2 vertex offset: [on, bi, dirMode, uvSet], [intensity, maskK, cameraOffset, 0],
    // [dir], [OffsetTex ST], [OffsetMaskTex ST]. Samplers ride the NPR-only units 14 and 15.
    uniform vec4 uVoff[5];
    uniform sampler2D uVoffTex;
    uniform sampler2D uVoffMask;
    out vec3 vNormal;
    out vec3 vObjNormal;
    out vec3 vTangent;
    out vec2 vUv1;
    out vec3 vView;
    out vec2 vUv;
    out vec3 vObjPos;
    out float vPivotDepth;
    out vec3 vCamObj;
    void main() {
      vec3 furPos = aPosition;
      if (uFur[0].x > 0.5 && aUv1.x > 0.0) {
        // Retail prepass vertex stage: shell l = uv1.x moves along the normal bent toward
        // gravity, by length x 0.01 x l x direction-map alpha (metres, Y up).
        vec3 fn = normalize(aNormal);
        float fl = aUv1.x;
        vec3 fd = fn * (1.0 - uFur[0].z) + vec3(0.0, -uFur[0].z, 0.0);
        float fa = uFur[0].w > 0.5 ? textureLod(uLayerMaskTex, aUv, 0.0).a : 0.5;
        furPos += mix(fn, fd, (0.5 - 0.5 * fn.y) * fl) * (uFur[0].y * 0.01 * fl * fa);
      }
      vCamObj = (inverse(uModelView) * vec4(0.0, 0.0, 0.0, 1.0)).xyz;
      if (uVoff[0].x > 0.5 || uVoff[1].z > 0.0) {
        // VFXBaseV2 vertex stage (index.py _vfx2_vertex_offset) at time 0, customY 0 and
        // white vertex colour, evaluated in object space: the world-axis mode uses the
        // authored axis as an object axis, since the preview has no placement transform.
        vec3 vo = vec3(0.0);
        if (uVoff[0].x > 0.5) {
          vec3 dir = uVoff[0].z > 1.5 ? normalize(aNormal) : uVoff[2].xyz;
          vec2 ouv = mix(aUv, aUv1, uVoff[0].w);
          float t = textureLod(uVoffTex, ouv * uVoff[3].xy + uVoff[3].zw, 0.0).x;
          t = t * (1.0 + uVoff[0].y) - uVoff[0].y;
          float m = textureLod(uVoffMask, ouv * uVoff[4].xy + uVoff[4].zw, 0.0).x;
          vo = dir * uVoff[1].x * t * (1.0 + uVoff[1].y * (m - 1.0));
        }
        vec3 toCam = vCamObj - furPos;
        float camDist = length(toCam);
        vo += toCam / max(camDist, 1e-6) * (min(uVoff[1].z, max(0.0, camDist - 1.0)) + 0.001);
        furPos += vo;
      }
      vec4 viewPos = uModelView * vec4(furPos, 1.0);
      vPivotDepth = -uModelView[3].z;
      vNormal = mat3(uModelView) * aNormal;
      vObjNormal = aNormal;
      vTangent = mat3(uModelView) * aTangent;
      vUv1 = aUv1;
      vObjPos = aPosition;
      vView = viewPos.xyz;
      vUv = aUv;
      gl_Position = uProjection * viewPos;
      if (uOutline.x > 0.0) {
        // CharacterOutline shell using the posed FBX normal in place of
        // the game's additional smoothed outline-normal stream.
        vec2 mask = uUseOutlineMask ? textureLod(uOutlineMask, aUv, 0.0).rg : vec2(1.0);
        vec2 projected = vec2(uProjection[0].x, uProjection[1].y) * vNormal.xy;
        vec2 dir = projected / max(length(projected), 1e-6);
        float halfFov = atan(1.0 / uProjection[1].y);
        float fade = clamp(gl_Position.w * halfFov * 4.5836625, 0.0, uOutlineFx.x > 0.0 ? uOutlineFx.x : 1.0);
        vec2 offset = dir * (0.39269909 / halfFov) * uOutline.x * fade * 0.005 * uViewport.y / uViewport;
        vec2 minimum = min((uOutlineFx.y > 0.0 ? uOutlineFx.y : 1.5707964) / halfFov, max(gl_Position.w, 0.0)) / uViewport;
        gl_Position.xy += sign(offset) * max(abs(offset), minimum) * mask.r;
        viewPos.z -= 0.1 * uOutline.y * mask.g;
        vec4 shifted = uProjection * viewPos;
        gl_Position.z = gl_Position.w * shifted.z / max(abs(shifted.w), 1e-6);
      }
    }
  `;

  // Shared with the WebGL1 fallback. Keep the original samples intact for
  // emission masks and alpha testing, even when a layer changes the lighting.
  const MODEL_HGRP_INPUTS = `
    uniform sampler2D uNormalTexture;
    uniform float uHasNormal;
    uniform vec4 uNormalSt;
    uniform vec4 uEmissionSt;
    uniform vec4 uUvSets; // base, normal/MRO, emission, detail
    uniform vec3 uRimColor;
    uniform vec3 uRimParams; // bias, power, vertex normal weight
    uniform vec4 uPbrA; // metallic, smoothness, roughMin, roughMax
    uniform vec4 uPbrB; // aoStrength, normalScale, brighterScale, tintCover
    uniform vec2 uPbrC; // baseTextureMapCount, hdrPass
    uniform vec3 uEmissiveCfg; // mode (0 legacy, 1 map, 2 mask, 3 no map), maskChannel, albedoAffect
    uniform mat3 uEmissionGBA;

    vec3 sceneryMro(float baseAlpha, vec4 mask, vec4 normalMap) {
      if (uPbrC.x < 0.5) {
        return uHasMask > 0.5 ? mask.rgb : vec3(uPbrA.x, 0.55, 1.0);
      }
      // Packed NRO uses RG for normals and BA for roughness and occlusion.
      float metal = uPbrC.x < 1.5 ? baseAlpha : uPbrA.x;
      return vec3(metal, uHasNormal > 0.5 ? normalMap.ba : vec2(0.55, 1.0));
    }
    vec3 hgrpEmission(vec3 albedo, float baseAlpha, vec4 mask, vec4 normalMap, vec4 glow, float facing) {
      vec3 radiance;
      if (uEmissiveCfg.x > 2.5) {
        float edge = 1.0 - pow(clamp(abs(facing) + uRimParams.x, 0.0, 1.0), max(uRimParams.y, 1e-4));
        radiance = uEmission + uRimColor * edge;
      } else if (uEmissiveCfg.x > 1.5) {
        float ch = uEmissiveCfg.y;
        float value = baseAlpha;
        if (uPbrC.x > 0.5 && ch > 1.5) {
          value = uHasNormal > 0.5 ? (ch < 2.5 ? normalMap.b : normalMap.a) : 0.0;
        } else if (ch > 2.5) {
          value = uHasMask > 0.5 ? mask.a : 0.0;
        }
        radiance = uEmission * clamp((value - 0.05) / 0.9, 0.0, 1.0);
      } else {
        radiance = uEmission * glow.r + uEmissionGBA * glow.gba;
      }
      return radiance * mix(albedo, vec3(1.0), uEmissiveCfg.z);
    }
  `;

  // CharacterNPR treats ramp RGB as UNORM data. In particular a dark,
  // nearly grey texel must not become a saturated hue by division by its
  // own luminance. Restore the *surface's* luminance after chroma weighting.
  const MODEL_RAMP_TINT = `
    vec3 rampTint(vec3 surface, vec3 ramp) {
      float chroma = max(max(ramp.r, ramp.g), ramp.b) - min(min(ramp.r, ramp.g), ramp.b);
      vec3 tinted = surface * mix(vec3(1.0), ramp, chroma);
      return tinted * clamp(luma(surface) / max(luma(tinted), 0.001), 0.0, 1.5);
    }
  `;

  // Static, unoccluded preview of the Lab's CharacterNPR forward programs.
  // Use the orbit basis for the actor axes. There is no live head transform,
  // shadow atlas, character light buffer or temporal resolve in the FBX.
  const MODEL_CHARACTER_LIGHTING = `
    uniform mat4 uModelView;
    uniform vec4 uOutline;
    uniform vec4 uOutlineTint; // linear _OutlineTintColor, w on
    uniform vec3 uNprShadow; // brightness, saturation, scalar specular
    uniform float uSplitScale; // negative without a split hair normal
    uniform float uHairShader; // HGRP_CharacterNPR_Hair (index.py npr.hair)
    uniform float uSpecMode; // negative without a specular ramp
    uniform sampler2D uSpecRamp;
    uniform bool uHasSkinLut;
    uniform sampler2D uSkinLut;
    uniform bool uHasFace;
    uniform sampler2D uFaceSdf;
    uniform sampler2D uFaceMask;
    uniform vec3 uFaceRim;
    uniform vec2 uFaceScales;
    uniform bool uHasHighlight;
    uniform sampler2D uHighlight;
    uniform vec2 uHighlightShift;
    uniform vec4 uStrands; // two shifts, secondary width and edge fade
    // CharacterNPR_Hair _SPECULAR_LINE (index.py npr.line): [use map, amount, value, range],
    // [intensity, saturation, map bound, on], [LineMap ST]. The map rides unit 12.
    uniform vec4 uHairLine[3];
    uniform vec3 uStrandParams; // direction, intensity, weight
    uniform vec3 uSecondary;
    uniform sampler2D uStroke;
    uniform vec4 uStrokeSt;
    uniform float uStrokeScale;
    uniform sampler2D uMatcap;
    uniform vec4 uMatcapColor;
    uniform float uMatcapScale; // negative without an iris matcap
    uniform vec3 uEyeTint;
    uniform vec3 uEyeGlint;
    uniform vec3 uEyeScatter;
    // CharacterNPR _MATCAP_ENV_REFLECTION_ON: rgb = _MatcapColor, w > 0.5 when
    // the matcap on unit 15 replaces the probe radiance.
    uniform vec4 uMatEnv;
    // CharacterNPR _ANISOTROPY_SPECULAR_ON: [on, geometry tangent, DirectionMain,
    // IntensityMultiplier], [DirectionAdditional, OffsetAdditional], ColorAdditional.
    uniform vec4 uAniso[2];
    // CharacterNPR _CLEARCOAT: [on, smoothness, metallic, mapped normal], [linear colour].
    // The mask shares unit 12 with the face mask; faces never carry a coat.
    uniform vec4 uCoat[2];
    // CharacterNPR _SILK_STOCKINGS (index.py _character_silk), dry state:
    // [on, MinAffect, MaxAffect, SpecularInt x SpecularMinAtMinWetness],
    // [linear DryColor, AnisoDirection], [linear SilkStockingsColor, SpecularValue],
    // [SpecularFalloff, Advance]. The Advance mask rides unit 7 into gSilkMask.
    uniform vec4 uSilk[4];
    vec3 gGeomN = vec3(0.0, 0.0, 1.0);
    float gCoatMask = 0.0;
    vec4 gSilkMask = vec4(1.0);
    // Retail coat lobe: returns the coat specular and the Fresnel x mask term.
    vec3 envRadiance(vec3 n, vec3 v, float rough);
    vec3 envBrdf(vec3 f0, float rough, float nv);
    vec3 coatLobe(vec3 n, vec3 v, vec3 h, bool ramp, out vec3 fc, out vec3 env) {
      vec3 cn = uCoat[0].w > 0.5 ? n : gGeomN;
      float r = 1.0 - uCoat[0].y;
      float a = max(r * r, 0.0078125), a2 = a * a;
      vec3 c0 = uCoat[1].rgb * mix(0.04, 1.0, uCoat[0].z);
      float nh = dot(cn, h), nv = clamp(dot(cn, v), 0.0, 1.0);
      // _SPEC_RAMP_ON tints the coat F0 by the specular ramp at (NdotV^2, 0.5).
      if (ramp) c0 *= texture(uSpecRamp, vec2(nv * nv, 0.5)).rgb;
      float f = pow(1.0 - clamp(dot(v, h), 0.0, 1.0), 5.0);
      fc = (c0 * (1.0 - f) + f) * gCoatMask;
      float d = (nh * a2 - nh) * nh + 1.0;
      env = envRadiance(cn, v, r) * envBrdf(c0, r, max(nv, 1e-3)) * gCoatMask;
      return clamp(fc * (a2 / max(d * d, 1e-12)) * (0.5 / (2.0 * nv + a + 1e-4)), 0.0, 20.0);
    }
    uniform vec3 uAnisoColor;
    // Retail anisotropic GGX term without the 1/pi factor.
    float anisoGgx(vec3 n, vec3 t, vec3 b, vec3 h, float a, float k) {
      float at = (1.0 + k) * a, ab = (1.0 - k) * a, atb = at * ab;
      vec3 w = vec3(ab * dot(t, h), at * dot(b, h), atb * dot(n, h));
      float ww = dot(w, w);
      float num = atb * atb * atb, den = ww * ww;
      return num != den ? num / max(den, 1e-30) : 1.0;
    }

    // Probe radiance for the environment specular term. The matcap variant
    // samples the view-space normal, as the retail ForwardLit DXBC does.
    vec3 envRadiance(vec3 n, vec3 v, float rough) {
      if (uMatEnv.w > 0.5) {
        vec2 uv = normalize(n).xy * 0.5 + 0.5;
        return srgbToLinear(texture(uMatcap, uv).rgb) * uMatEnv.rgb;
      }
      return studioSky(reflect(-v, n), rough);
    }

    vec3 safeUnit(vec3 p) { return p * inversesqrt(max(dot(p, p), 1e-12)); }
    vec4 lookup(sampler2D map, vec2 uv) {
      vec2 edge = 0.5 / vec2(textureSize(map, 0));
      return textureLod(map, clamp(uv, edge, 1.0 - edge), 0.0);
    }
    vec4 diffuseRamp(float d) {
      // The Lab resolves mip-zero samples over time. Here filter only
      // subpixel changes across the narrow colour bands in a single frame.
      float width = float(textureSize(uRampTexture, 0).x);
      float x = clamp(0.5 + 0.5 * d, 0.0, 1.0);
      float lod = log2(clamp(fwidth(x) * width, 1.0, 16.0));
      float edge = min(0.5, exp2(ceil(lod)) * 0.5 / width);
      return textureLod(uRampTexture, vec2(clamp(x, edge, 1.0 - edge), 0.5), lod);
    }
    vec3 characterShadow(vec3 base) {
      // EndfieldSampleFlattenedLut32: sRGB coordinates, linear result.
      if (uHasSkinLut && all(equal(textureSize(uSkinLut, 0), ivec2(1024, 32)))) {
        vec3 p = toSrgb(base) * 31.0;
        vec2 uv = (p.rg + 0.5) / vec2(1024.0, 32.0);
        float slice = floor(p.b);
        vec2 a = uv + vec2(slice / 32.0, 0.0);
        vec2 b = uv + vec2(min(slice + 1.0, 31.0) / 32.0, 0.0);
        return mix(srgbToLinear(textureLod(uSkinLut, a, 0.0).rgb),
                   srgbToLinear(textureLod(uSkinLut, b, 0.0).rgb), fract(p.b));
      }
      return max(vec3(0.0), mix(vec3(luma(base)), base, uNprShadow.y)) * uNprShadow.x;
    }

    // EndfieldCharacterSkinRecovered: mirror the light-side SDF, retaining
    // geometric lighting on the features selected by the green mask.
    float faceLight(vec2 uv, vec3 light, vec3 right, vec3 front, float nl, float feature) {
      vec2 local = vec2(dot(light, right), dot(light, front));
      local *= inversesqrt(max(dot(local, local), 1e-8));
      vec2 coord = vec2(local.x > 0.0 ? uv.x : 1.0 - uv.x, uv.y);
      vec2 sdf = lookup(uFaceSdf, coord).rg;
      float cut = clamp(1.0 - local.y, 0.002, 1.998);
      float band = smoothstep(max(cut - 1.0, 0.0), min(cut, 1.0), 0.5 * (sdf.r + sdf.g));
      return mix(2.0 * band + max(local.y, 0.0) - 1.0, nl, feature);
    }

    // EndfieldCharacterHairRecovered: the two shifted strand highlights
    // use the BA normal independently of the diffuse RG normal.
    // Retail _SPECULAR_LINE: m = lerp(stripe, 1 - LineMap.r, UseLineMap), stripe =
    // ceil(max(frac(LineAmount * u) - 0.5, 0)); m = lerp(1, m, LineIntensity); the first
    // strand highlight lifts it to 1; a line lobe (strand shifted by LineValue, exponent
    // trunc(200 (1 - LineRange))) gates it, then _Specular. The diffuse is scaled by m
    // and saturated by lerp(LineSaturation, 1, m).
    vec3 hairLine(vec2 uv, vec3 n, vec3 v, vec3 light, vec3 up, vec3 right, vec4 mask, vec3 diffuse) {
      vec3 direction = safeUnit(up + right * uStrandParams.x);
      vec3 strand = safeUnit(direction - n * dot(n, direction));
      vec3 planeV = v - up * dot(v, up);
      vec3 h = safeUnit(safeUnit(light + 2.0 * (planeV + up * dot(light, up))) + v);
      float t1 = dot(safeUnit(strand + n * (2.0 * uStrands.x - 1.0)), h);
      float first = pow(max(1.0 - t1 * t1, 0.0), 100.0) * mask.g;
      float tl = dot(safeUnit(strand + n * (2.0 * uHairLine[0].z - 1.0)), h);
      float lobe = pow(max(sqrt(max(1.0 - tl * tl, 0.0)), 1e-4), floor(200.0 * max(1.0 - uHairLine[0].w, 0.0)));
      float stripe = ceil(max(fract(uHairLine[0].y * uv.x) - 0.5, 0.0));
      float lineMap = uHairLine[1].z > 0.5 ? 1.0 - texture(uFaceMask, uv * uHairLine[2].xy + uHairLine[2].zw).r : 1.0;
      float m = mix(stripe, lineMap, uHairLine[0].x);
      m = mix(1.0, m, uHairLine[1].x);
      m = mix(m, 1.0, first);
      m = mix(1.0, m, lobe);
      m = mix(1.0, m, uNprShadow.z);
      vec3 c = diffuse * m;
      return mix(vec3(luma(c)), c, mix(uHairLine[1].y, 1.0, m));
    }

    vec3 hairSpec(vec2 uv, vec3 n, vec3 v, vec3 light, vec3 up, vec3 right, vec4 mask) {
      if (uStrandParams.z <= 0.0 || uSpecMode < 0.0) return vec3(0.0);
      vec3 direction = safeUnit(up + right * uStrandParams.x);
      vec3 strand = safeUnit(direction - n * dot(n, direction));
      vec3 planeV = v - up * dot(v, up);
      vec3 planeN = n - up * dot(n, up);
      float facing = clamp(dot(safeUnit(planeV), safeUnit(planeN)), 0.0, 1.0);
      float edge = uStrands.w > 0.0 ? pow(facing, uStrands.w) : 1.0;
      vec3 projected = planeV + up * dot(light, up);
      vec3 h = safeUnit(safeUnit(light + 2.0 * projected) + v);
      vec2 shift = 2.0 * uStrands.xy - 1.0;
      if (uStrokeScale != 0.0) {
        shift += (texture(uStroke, uv * uStrokeSt.xy + uStrokeSt.zw).r * 2.0 - 1.0) * uStrokeScale;
      }
      float t1 = dot(safeUnit(strand + n * shift.x), h);
      float t2 = dot(safeUnit(strand + n * shift.y), h);
      float first = pow(max(1.0 - t1*t1, 0.0), 100.0) * mask.g;
      float second = pow(max(1.0 - t2*t2, 1e-8), floor(max(1.0 - uStrands.z, 0.0) * 200.0) * 0.5);
      vec3 primary = edge * first * lookup(uSpecRamp, vec2(first, t1 > 0.0 ? edge*edge : 0.0)).rgb;
      float peak = max(primary.r, max(primary.g, primary.b));
      vec3 secondary = edge * second * mask.a * srgbToLinear(uSecondary);
      return (0.2 * mask.g * primary * uStrandParams.y + secondary * (1.0 - peak)) * uStrandParams.z;
    }

    vec3 characterShade(vec3 base, vec3 n, vec3 specN, vec3 v, vec2 uv, vec4 mask, float baseAlpha) {
      vec3 right = normalize(uModelView[0].xyz);
      vec3 up = normalize(uModelView[1].xyz);
      vec3 front = normalize(uModelView[2].xyz);
      vec3 camera = vec3(0.0, 0.0, 1.0);
      vec3 light = normalize(vec3(-0.28, 0.78, 0.56));
      float nl = dot(n, light);
      float nv = clamp(dot(n, v), 0.0, 1.0);
      bool hair = uSplitScale >= 0.0;
      bool eye = uMatcapScale >= 0.0;
      // Packed RGBA replaces the uniform fallbacks on cloth and hair. The
      // retail CharacterNPR_Hair ForwardLit reads that map's R as the strand
      // tangent blend, never as metal: its lit albedo is base * 0.96.
      float metal = hair || uHairShader > 0.5 ? 0.0 : uHasMask > 0.5 ? mask.r : uPbrA.x;
      float spec = uHasMask > 0.5 ? mask.g : uNprShadow.z;
      float rough = clamp(1.0 - (uHasMask > 0.5 ? mask.a : uPbrA.y), 0.045, 1.0);
      float surface = uHasMask > 0.5 ? mask.b : (eye ? 1.0 : baseAlpha);
      vec3 faceTint = vec3(1.0);
      if (uHasFace) {
        vec3 features = texture(uFaceMask, uv).rgb;
        nl = faceLight(uv, light, right, front, nl, features.g);
        spec *= features.g;
        float area = features.r * mix(clamp(front.z + 0.5, 0.0, 1.0), 1.0, features.g);
        float rim = 0.85 * (1.0 - nv) * area * mix(uFaceScales.x, uFaceScales.y, features.b);
        faceTint = mix(faceTint, srgbToLinear(uFaceRim), clamp(rim, 0.0, 1.0));
      }
      bool silk = uSilk[0].x > 0.5 && !hair && !eye;
      float silkK = 0.0;
      if (silk) {
        // Retail ForwardLit: affect = lerp(Min, Max, min(1, (1.05 - N.V)^(2 x base alpha)));
        // albedo = lerp(albedo x DryColor, SilkStockingsColor, affect).
        float sa = clamp(baseAlpha, 0.0, 1.0);
        float edge = min(1.0, pow(1.05 - nv, 2.0 * sa));
        base = mix(base * uSilk[1].rgb, uSilk[2].rgb, mix(uSilk[0].y, uSilk[0].z, edge));
        silkK = uSilk[3].y > 0.5 ? -clamp(gSilkMask.g * 2.0 - 1.0, -0.95, 0.95)
                                 : mix(uSilk[1].w, 0.5, clamp(0.5 * sa, 0.0, 1.0));
        silkK *= 1.0 - clamp(uSilk[3].x * sa, 0.0, 1.0);
      }
      vec3 eyeLight = vec3(0.0);
      if (eye) {
        vec2 xy = fract(uv) * 2.0 - 1.0;
        float outside = step(1.0, dot(xy, xy));
        base *= srgbToLinear(uEyeTint) * mix(vec3(1.0), uEyeGlint, outside) * mix(vec3(1.0), uEyeScatter, baseAlpha);
        vec3 sphere = vec3(-xy * uMatcapScale, sqrt(max(0.0, 1.0 - dot(xy, xy))));
        vec3 eyeN = perturbViewNormal(n, vView, uv, sphere);
        vec4 mc = lookup(uMatcap, eyeN.xy * 0.5 + 0.5);
        eyeLight = (srgbToLinear(mc.rgb) * uMatcapColor.a + mc.a * uMatcapColor.rgb) * (1.0 - outside);
      }

      // EndfieldHGRPRecoveredLiveShadowEnergy, unoccluded endpoint.
      vec4 ramp = diffuseRamp(nl);
      float weight = min(surface, ramp.a);
      float viewMask = surface * diffuseRamp(dot(n, camera)).a;
      float scale = 0.96 * (1.0 - metal);
      vec3 shadow = characterShadow(base) * (scale * 0.7);
      vec3 dark = shadow * 0.65;
      dark = mix(vec3(luma(dark)), dark, 1.2);
      vec3 shade = mix(dark, shadow, min(viewMask + ramp.a, 1.0));
      vec3 diffuse = rampTint(mix(shade, base * scale * faceTint, weight), ramp.rgb);

      vec3 glint = eyeLight;
      if (hair && uHairLine[1].w > 0.5) diffuse = hairLine(uv, specN, v, light, up, right, mask, diffuse);
      if (hair) {
        glint += hairSpec(uv, specN, v, light, up, right, mask);
      } else if (!eye) {
        vec3 h = normalize(light + 2.0 * normalize(vec3(camera.x, light.y, camera.z)) + 3.0 * v);
        float nh = dot(n, h);
        float a = max(rough * rough, 0.0078125), a2 = a * a;
        float d = (nh * a2 - nh) * nh + 1.0;
        float distribution = a2 / max(d*d, 1e-12);
        vec3 f0 = mix(vec3(0.04 * spec), base, metal);
        vec3 lobe2 = vec3(0.0);
        if (uAniso[0].x > 0.5) {
          vec3 t0 = uAniso[0].y > 0.5 ? perturbViewNormal(n, vView, uv, vec3(1.0, 0.0, 0.0)) : cross(n, up);
          vec3 t = safeUnit(t0 - n * dot(t0, n));
          vec3 b = cross(n, t);
          distribution = anisoGgx(n, t, b, h, a, uAniso[0].z * spec);
          f0 = mix(vec3(0.04 * mix(1.0, uAniso[0].w, spec)), base, metal);
          float d2 = anisoGgx(n, t, b, normalize(h + v * uAniso[1].y), a, uAniso[1].x * spec);
          lobe2 = f0 * srgbToLinear(uAnisoColor) * spec * clamp(d2, 0.0, 20.0);
        }
        if (silk) {
          // Silk lobe: tangent-frame GGX at H = normalize(L + V x SpecularValue), clamped to 20,
          // scaled by SpecularInt (x mask.r with Advance), added beside the base lobe.
          vec3 st0 = perturbViewNormal(n, vView, uv, vec3(1.0, 0.0, 0.0));
          vec3 st = safeUnit(st0 - n * dot(st0, n));
          float ds = anisoGgx(n, st, cross(n, st), safeUnit(light + v * uSilk[2].w), a, silkK);
          lobe2 += f0 * clamp(ds, 0.0, 20.0) * uSilk[0].w * (uSilk[3].y > 0.5 ? gSilkMask.r : 1.0);
        }
        float ggx = clamp(distribution * 0.5 / (nv*2.0 + a + 1e-4) - 0.000061035, 0.0, 20.0);
        glint += ggx * f0 + lobe2;
        if (uSpecMode >= 0.0) {
          float x = mix(distribution * (a2 + 1e-4), nv*nv, uSpecMode);
          glint *= lookup(uSpecRamp, vec2(x, (1.0 - metal) * rough)).rgb;
        }
        if (uHasHighlight) {
          vec2 shift = vec2(dot(v, right), dot(v, up)) * uHighlightShift;
          glint += texture(uHighlight, uv + shift).rgb;
        }
      }
      vec3 coatEnv = vec3(0.0);
      if (uCoat[0].x > 0.5 && !hair && !eye) {
        vec3 hc = normalize(light + 2.0 * normalize(vec3(camera.x, light.y, camera.z)) + 3.0 * v);
        vec3 fc;
        vec3 coat = coatLobe(n, v, hc, uSpecMode >= 0.0, fc, coatEnv);
        diffuse *= mix(vec3(1.0), 1.0 - fc, gCoatMask);
        glint = glint * (1.0 - fc) * (1.0 - fc) + coat;
      }
      // Neutral studio light substitutes for Overview's per-frame light
      // descriptors. Retain a sky reflection on metallic accessories.
      float ambientY = uHasMask > 0.5 ? n.y : 0.0;
      float energy = 2.0 + 0.6 * clamp(ambientY + 0.15, 0.0, 1.0);
      float specEnergy = mix(0.7, 1.0, weight) * (0.5 + 0.5 * weight);
      vec3 env = uMatEnv.w > 0.5
        ? envRadiance(specN, v, rough) * envBrdf(mix(vec3(0.04), base, metal), rough, nv)
        : studioSky(reflect(-v, specN), rough) * envBrdf(base, rough, nv) * metal;
      return energy * (diffuse + glint * specEnergy) + env + coatEnv;
    }
  `;

  const MODEL_FRAGMENT_SHADER_300 = `#version 300 es
    precision highp float;
    in vec3 vNormal;
    in vec3 vObjNormal;
    in vec3 vTangent;
    in vec2 vUv1;
    uniform vec3 uScatter;
    in vec3 vView;
    in vec2 vUv;
    in vec3 vObjPos;
    in float vPivotDepth;
    in vec3 vCamObj;
    // Hidden/VLB_HGRP_SinglePass (published blend.vlb): [on, _BlendMode, _FresnelPow, _AttenuationLerpLinearQuad],
    // [_GlareFrontal, _GlareBehind, _AlphaOutside, _AlphaInside], [linear _ColorFlat], _ConeParams0,
    // _ConeParams1, _DistanceFallOff, [_ConeGeomProps apex offset, _TiltVectorX, _TiltVectorY, -].
    uniform vec4 uVlb[7];
    // HGRP/Effect/VFXFakeVolumeFog (published blend.fvf): [_FogColor.a, -, -, on],
    // [_FogExponent, _FogDensity, _TintColorAlpha, _CubEdgeFade],
    // [_HeightOffset, _HeightFalloff, _VerticalFalloffMin, _VerticalFalloffMax],
    // [_NearFadeDistance, _canWalkIn, -, -], [linear _FogColor.rgb]; uFogBox maps
    // model space to the renderer's unit cube.
    uniform vec4 uFvf[5];
    uniform mat4 uFogBox;
    uniform vec3 uColor;
    uniform sampler2D uTexture;
    uniform float uHasTexture;
    uniform vec4 uTint;
    uniform float uAvatar;
    uniform vec3 uAvatarBase;
    uniform vec3 uAvatarTint;
    uniform vec3 uAvatarAdd;
    uniform vec3 uEmission;
    uniform sampler2D uEmissionTexture;
    uniform float uHasEmissionTexture;
    uniform float uAlphaClip;
    uniform float uAlphaNro;
    uniform vec2 uCrossCard; // TreeFoliageCardMeshLod cross-card view culling: threshold, fade (fade < 0 = off)
    uniform float uEffect;
    uniform float uPremultiply;
    uniform float uInspection;
    uniform float uChannel;
    uniform vec4 uUvTransform;
    uniform vec2 uMirrorOnce;
    // Game shading: 0 generic preview, 1 CharacterNPR, 2 HGRP Lit/Foliage PBR.
    uniform float uShading;
    uniform sampler2D uRampTexture;
    uniform float uHasRamp;
    uniform sampler2D uMaskTexture;
    uniform float uHasMask;
    ${MODEL_HGRP_INPUTS}
    uniform sampler2D uLayerBaseTex;
    uniform sampler2D uLayerBumpTex;
    uniform sampler2D uLayerMaskTex;
    uniform vec4 uLayerCfg; // x: enabled, y: src, z: heightTransition (>0 enables height blend), w: bumpScale
    uniform vec4 uLayerSt;
    uniform vec3 uLayerTop; // x: bumpedWeight, y: threshold, z: smoothness
    uniform vec4 uLayerTint; // rgb: sRGB tint, w: brighterScale
    uniform sampler2D uDetailTexture;
    // LitEffect _PARALLAX_MAP glow (published blend.parallax). The 16-sampler budget is
    // full, so height/noise/mask reuse the character units 9/10/11 (uSpecRamp/uSkinLut/uFaceSdf).
    uniform vec4 uPxA; // _ParallaxStrength, _ParallaxMarchNum, _ParallaxTilling, _ParallaxNoiseMapTilling
    uniform vec4 uPxB; // _ParallaxFresnelStrength, _ParallaxMaskChannel, _ParallaxMapUVType, _ParallaxIntensity
    uniform vec4 uPxCfg; // x on, y mask map
    uniform vec3 uPxColor; // linear _ParallaxColor
    uniform vec3 uPxDark; // linear _ParallaxColorDark
    // CharacterNPR _PARALLAX_MAP (published blend.characterParallax): [march, scale, _BaseColor.a, on],
    // [linear colour, alpha factor], _ParallaxTex_ST. Height on the layer unit 5.
    uniform vec4 uCpx[3];
    // HGRP CharacterNPR _UV2_COLOR (index.py _character_uv2_color): x on, y _ViewFade;
    // [1] root tint, [2] depth tint (linear). Mask on unit 6 through vertex uv1.
    uniform vec4 uUv2c[3];
    // CharacterNPR fur shells, laid out beside the vertex stage declaration. The noise map
    // rides the layer bump unit 6 and the direction map the layer mask unit 7.
    uniform vec4 uFur[5];
    uniform float uNprSpec; // CharacterNPR _Specular without a mask map
    uniform vec4 uDetailSt;
    uniform vec4 uDetailParams; // mode, mask source, normal strength, PBR strength
    // HGRP Lit _TRI_CHANNEL_MASK: uTriCfg = enabled, mask UV set, R override, R UV set;
    // uTriScale = channel scales + R tiling; colours carry linear RGB + weight in w.
    uniform vec4 uTriCfg;
    uniform vec4 uTriSt;
    uniform vec4 uTriScale;
    uniform vec3 uTriOffset;
    uniform vec4 uTriCol[3];
    uniform vec3 uTriRough;
    uniform vec3 uTriMetal;
    // Set when the shading mask already holds absolute roughness (tri-channel mask).
    float gRoughDirect = 0.0;
    // HGRP Lit _MACRO_NORMAL_MAP on uv0 (unit 13): enabled, normal scale, AO strength.
    uniform vec3 uMacro;
    float gAoMul = 1.0;
    // HGRP Lit _INTERIOR_PARALLAX (index.py _interior_parallax), map on unit 14:
    // [on, uv set, alpha from NRO.a, _BaseColor.a], [IoR, tiling, room depth,
    // texture roughness], [linear _InteriorDepthColor rgb, its alpha].
    uniform vec4 uInt[3];
    // HGRP Lit _FAKE_VOLUME (index.py _fake_volume), mask on unit 14: [on, IoR,
    // fresnel power, alpha from NRO.a], crack [height scale, depth, steps,
    // tiling], [linear crack tint, crack uv set], [linear base rgb * a,
    // _BaseColor.a], refraction [height scale, depth, steps, tiling], [linear
    // tint, uv set], [linear scatter albedo, refraction on], [extinction, crack
    // by parallax search instead of cone steps], dust [depth, tiling, uv set,
    // on], [linear dust tint].
    uniform vec4 uFv[10];
    // HGRP Lit/LitFactoryBuilding _MATCAP: _MatcapMapStrength (0 = off); the
    // map on unit 15 adds to emission at view-space N.xy * 0.5 + 0.5.
    uniform float uLitMatcap;
    // HGRP Lit _FAKEGLINT (index.py _fake_glint): [on, _GlintStrength, _GlintScale,
    // _GlintThreshold], [_GlintFadeDistance, _GlintUVChannel, apply layer blend,
    // inverse], [linear _GlintColor.rgb * a].
    uniform vec4 uGlint[3];
    // HGRP CharacterNPR _PUPPET (index.py _character_puppet), on uv1 at time 0:
    // [0] mode (1 pattern, 2 dcurve), smooth, top, down (below 0: P.g mask);
    // [1] metallic, roughness, edge location, use pattern RGB; [2..4] linear
    // base, tint or light, edge colours (w = weight); [5] pattern ST or curve
    // scale. The pattern map is on unit 13.
    uniform vec4 uPup[6];
    // HGRP CharacterNPR _STYLIZED_FRESNEL (index.py _stylized_fresnel), time 0:
    // [0] on, pow, hardness, bias; [1] amount, invert, use normal map, noise bias
    // scale; [2] linear colour, emission (A); [3] noise ST; [4] contrast, uv1,
    // noise uses RGB, shadow intensity. The noise map is on unit 8.
    uniform vec4 uSfr[5];
    vec3 gSfrEmit = vec3(0.0);
    // HGRP CharacterNPR _CHARACTER_VFX_SPECIAL (index.py _character_vfx_special),
    // time 0: [0] on, main uv1, blend uv1, main R as alpha; [1] linear colour x
    // intensity, colour alpha; [2] blend tint; [3] fresnel colour; [4] fresnel
    // bias, affect opacity, power, flip; [5] main ST; [6] blend ST; [7] dissolve
    // offset, blend R disturb, fresnel normal map, intensity; [8] alpha affects
    // the material. Main map on unit 11, blend map on unit 12.
    uniform vec4 uVfx[9];
    uniform vec4 uDetailOverlay;
    uniform float uDetailBrightness; // negative when no detail map is bound
    uniform vec4 uVfxCfg; // x: unlitVfx, y: mainRedAlpha, z: maskMode (0 none, 1 rgba, 2 redAlpha), w: maskClamp
    // HGRP mesh-VFX fragment (CharacterNPR_VFX / VFXBaseV2), published as blend.vfx2.
    uniform vec4 uV2A; // x: on, y: mainTexAsAlpha, z: _BlendMode, w: _ProcedureAlpha
    // HGRP/Erosion (uV2A.x == 4): uEroP = the published "erosion".p (21 values)
    // then (has noise, has detail, has ramp); uEroC = base, metal, noise tint,
    // edge, flow top, flow bottom (linear).
    uniform vec4 uEroP[12];
    uniform vec3 uEroC[6];
    uniform vec4 uV2Tint; // linear _TintColor.rgb * intensity, a * _TintColorAlpha
    uniform vec4 uV2Opt; // x: mask on, y: maskAsAlpha, z: blend on, w: blendAsAlpha
    uniform vec4 uV2BlendTint; // linear rgb, a
    uniform vec4 uV2Dist; // x: on, y: normal-packed, z: _Bi_Disturb, w: mask uses disturb
    uniform vec4 uV2DistI; // x: U, y: V intensity, z: main uses, w: blend uses
    uniform vec4 uV2Fres; // x: bias, y: power (<=0 off), z: flip, w: affect opacity
    uniform vec4 uV2FresColor;
    uniform vec4 uV2Out; // x: retail additive (SrcAlpha, One) output; y: dither on, z: _DitherAlphaExp, w: _DitherAlphaMode + _DitherAlphaEdge
    uniform vec4 uV2Uv[33]; // main, mask, blend, disturb, normal, SampleTex0-5: [st, rot m00 m01 m10 m11, uv0/uv1/polar/screen weights]
    // VFXBaseV2 _SAMPLE_TEXn chain (published vfx2.stex), samplers on units 2, 3, 5, 6, 7, 8.
    uniform vec4 uV2SC; // x: texture count (0 = fixed-slot path), y: _MainTexUseDisturb, z: _UseMask, w: _UseWeightTex
    uniform vec4 uV2SK[12]; // per texture: [Disturb1, Disturb2, Weight, Mask], [Blend, Dissolve, as-alpha, use disturb]
    uniform vec4 uV2SD[3]; // [_UseDisturb, _UseDisturb2, _Bi_Disturb, -], [U1, V1, normal1, -], [U2, V2, normal2, -]
    uniform vec4 uV2SW; // _WeightTexIntensity, _DisturbUseWeight, _DissolveUseWeight, -
    uniform vec4 uV2SDis[2]; // [_UseDissolve, schedule, edge sharp, emissive edge], [linear emissive rgb * intensity, -]
    // VFXBaseV2 _USE_LIGHTING: x on, y _RotateNormalToWorldUp (index.py vfx2.lit).
    uniform vec2 uV2Lit;
    uniform vec4 uV2Nrm; // x: _NORMAL_MAP fresnel normal on (unit 4), y: _NormalScale, zw: _ExpThreshold, _ExpIntensity
    uniform vec4 uV2Screen; // x: _UsePosYAsScreenV, y: _ScreenUVUseDepth, z: _LocalPivortSpace, w: viewport aspect h/w
    uniform vec2 uV2Viewport;
    uniform vec4 uV2Hg[6]; // two height bands: [down, top, smooth, affectColor], [affectAlpha, invert, on, -], linear colour
    uniform vec4 uV2Emis; // linear _EmissionColor.rgb, w: on (_EmissionTex on unit 1)
    uniform vec4 uV2EmisSt;
    // HGRP/Effect/VFXDecal (index.py _vfx_decal): x on (rgb * alpha again, as retail
    // writes rgb * a^2), y _USE_PARALLAX relief (depth on unit 5, crack mask on unit 6,
    // noise on unit 4 via slot 4), z _ParallaxScale, w _CrackNoiseIntensity;
    // uV2DecC linear _CrackColor, uV2DecN linear _CrackNoiseColor.
    uniform vec4 uV2Dec;
    uniform vec3 uV2DecC;
    uniform vec3 uV2DecN;
    // HGRP character overlay shadow (multiply decal), published as blend.overlay.
    uniform vec2 uOverlay; // x: on, y: _UseGrayAsAlpha
    uniform vec4 uFlatColor; // VFXCharacterOutline linear rgb * alpha, alpha; w > 0 enables
    out vec4 outColor;

    vec2 vfx2Uv(int slot, vec2 offset) {
      vec4 st = uV2Uv[slot * 3];
      vec4 rot = uV2Uv[slot * 3 + 1];
      vec4 w = uV2Uv[slot * 3 + 2];
      vec2 raw = vUv * w.x + vUv1 * w.y - 0.5;
      if (w.z != 0.0) {
        // Retail PolarUV set: (angle of uv0 about the centre in turns, twice the radius).
        vec2 c = vUv - 0.5;
        raw += vec2((atan(c.x, c.y) + 3.14159265) * 0.15915494, 2.0 * length(c)) * w.z;
      }
      if (w.w != 0.0) {
        // Retail ScreenUV set: aspect-corrected NDC (D3D pixel rows run downward)
        // scaled by the pivot's view depth.
        vec2 ndc = gl_FragCoord.xy / max(uV2Viewport, vec2(1.0)) * 2.0 - 1.0;
        ndc.y = -ndc.y;
        vec2 screen = vec2(ndc.x, ndc.y * uV2Screen.w);
        float depth = max(1.0, vPivotDepth);
        raw += screen * mix(1.0, depth, uV2Screen.y) * w.w;
      }
      vec2 r = vec2(dot(raw, rot.xy), dot(raw, rot.zw)) + 0.5;
      return r * st.xy + st.zw + offset;
    }

    vec4 vfx2SampleTex(int i, vec2 uv) {
      if (i == 0) return texture(uRampTexture, uv);
      if (i == 1) return texture(uMaskTexture, uv);
      if (i == 2) return texture(uLayerBaseTex, uv);
      if (i == 3) return texture(uLayerBumpTex, uv);
      if (i == 4) return texture(uLayerMaskTex, uv);
      return texture(uDetailTexture, uv);
    }
    // Retail disturb term from a Disturb accumulator: d = acc.x * (bi + 1) - bi;
    // normal-packed maps use (acc.w * d, acc.y) * 2 - 1 scaled by U.
    vec2 vfx2Disturb(vec4 acc, vec4 p) {
      float d = acc.x * (uV2SD[0].z + 1.0) - uV2SD[0].z;
      return p.z > 0.5 ? (vec2(acc.w * d, acc.y) * 2.0 - 1.0) * p.x : vec2(d * p.x, d * p.y);
    }

    vec3 srgbToLinear(vec3 c) {
      vec3 x = max(c, vec3(0.0));
      vec3 lo = x / 12.92;
      vec3 hi = pow((min(x, vec3(1.0)) + 0.055) / 1.055, vec3(2.4));
      vec3 hdr = pow(max(x, vec3(1.0)), vec3(2.2));
      return mix(mix(lo, hi, step(vec3(0.04045), x)), hdr, step(vec3(1.0001), x));
    }
    vec3 toSrgb(vec3 c) {
      vec3 x = clamp(c, 0.0, 1.0);
      return mix(x * 12.92, 1.055 * pow(x, vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), x));
    }
    // Endfield HGRP modified ACES tonemapper (post-shader.ts acesModified): preserves highlight hue.
    vec3 acesModified(vec3 x) {
      vec3 v = max(x, vec3(0.0));
      const mat3 IN = mat3(
        0.59719, 0.07600, 0.02840,
        0.35458, 0.90834, 0.13383,
        0.04823, 0.01566, 0.83777
      );
      const mat3 OUT = mat3(
         1.60475, -0.10208, -0.00327,
        -0.53108,  1.10813, -0.07276,
        -0.07367, -0.00605,  1.07602
      );
      vec3 a = IN * v;
      vec3 b = (a * (a + 0.0245786) - 0.000090537) / (a * (0.983729 * a + 0.4329510) + 0.238081);
      return clamp(OUT * b, 0.0, 1.0);
    }
    float luma(vec3 c) { return dot(c, vec3(0.2126, 0.7152, 0.0722)); }
    vec3 multiBounceAo(float ao, vec3 albedo) {
      vec3 a = 2.0404 * albedo - 0.3324;
      vec3 b = -4.7951 * albedo + 0.6417;
      vec3 c = 2.7552 * albedo + 0.6903;
      return max(vec3(ao), ((a * ao + b) * ao + c) * ao);
    }
    vec3 envBrdf(vec3 f0, float rough, float nv) {
      const vec4 c0 = vec4(-1.0, -0.0275, -0.572, 0.022);
      const vec4 c1 = vec4(1.0, 0.0425, 1.04, -0.04);
      vec4 r = rough * c0 + c1;
      float a004 = min(r.x * r.x, exp2(-9.28 * nv)) * r.x + r.y;
      vec2 ab = vec2(-1.04, 1.04) * a004 + r.zw;
      return f0 * ab.x + clamp(50.0 * f0.g, 0.0, 1.0) * ab.y;
    }
    float ggxSpec(float nh, float nv, float nl, float rough) {
      float a = max(rough * rough, 0.002025);
      float a2 = a * a;
      float d = nh * nh * (a2 - 1.0) + 1.0;
      float dist = a2 / max(3.14159265 * d * d, 1e-7);
      float vis = 0.5 / max(nl * sqrt(nv * nv * (1.0 - a2) + a2) + nv * sqrt(nl * nl * (1.0 - a2) + a2), 1e-4);
      return min(dist * vis, 64.0);
    }
    vec3 studioSky(vec3 dir, float rough) {
      float up = clamp(dir.y * 0.5 + 0.5, 0.0, 1.0);
      vec3 ground = vec3(0.11, 0.105, 0.10);
      vec3 horizon = vec3(0.34, 0.37, 0.42);
      vec3 zenith = vec3(0.56, 0.64, 0.78);
      vec3 base = mix(mix(ground, horizon, smoothstep(0.0, 0.52, up)), zenith, smoothstep(0.48, 1.0, up));
      float keyRefl = pow(max(dot(dir, normalize(vec3(0.45, 0.62, 0.64))), 0.0), mix(28.0, 3.0, rough));
      return base + vec3(0.95, 0.90, 0.82) * keyRefl * mix(0.65, 0.08, rough);
    }
    vec3 tangentNormal(vec2 rg, float scale) {
      vec2 nm = rg * 2.0 - 1.0;
      nm = mix(nm, vec2(0.0), step(abs(nm), vec2(0.012)));
      return vec3(nm * scale, sqrt(max(1e-10, 1.0 - dot(nm, nm))));
    }
    vec3 perturbViewNormal(vec3 n, vec3 viewPos, vec2 uv, vec3 tn) {
      vec3 dp1 = dFdx(viewPos);
      vec3 dp2 = dFdy(viewPos);
      vec2 du1 = dFdx(uv);
      vec2 du2 = dFdy(uv);
      // Normalization cancels the magnitude of the inverse UV determinant,
      // but mirrored islands still need its sign (Battle Sim cotangent frame).
      float orientation = sign(du1.x * du2.y - du1.y * du2.x);
      vec3 t = (dp1 * du2.y - dp2 * du1.y) * orientation;
      vec3 b = (dp2 * du1.x - dp1 * du2.x) * orientation;
      if (min(dot(t,t), dot(b,b)) <= 1e-18) return n;
      // These FBXs store XYZ tangents without handedness. Use the UV
      // derivative only to orient the authored frame and handle mirroring.
      vec3 projected = vTangent - n * dot(vTangent, n);
      if (dot(projected, projected) > 1e-8 * dot(vTangent, vTangent)) {
        vec3 authoredT = normalize(projected);
        vec3 authoredB = cross(n, authoredT);
        if (dot(authoredT, t) < 0.0) authoredT = -authoredT;
        if (dot(authoredB, b) < 0.0) authoredB = -authoredB;
        return normalize(authoredT * tn.x + authoredB * tn.y + n * tn.z);
      }
      return normalize(normalize(t) * tn.x + normalize(b) * tn.y + n * tn.z);
    }
    ${MODEL_RAMP_TINT}
    ${MODEL_CHARACTER_LIGHTING}
    // Retail HGRP Lit fake glint: a two-level hashed cell grid (world position,
    // or uv0/uv1 with a fixed third axis) whose level follows the screen-space
    // footprint. Each kept cell (hash z above the threshold) sparkles where its
    // random direction meets the view ray and the surface faces the camera.
    float glintCell(vec3 cell, float keep, vec3 vObj, float ndv) {
      vec3 h = fract((cell + vec3(6.2814, -0.1568, 0.0374)) * vec3(2.0973, -0.4567, 0.1031));
      h += dot(h.zyx, h.yzx + vec3(33.33, -11.11, 55.55));
      h = fract((h.zyx + h.yxz) * h);
      if (h.z < keep) return 0.0;
      float a = smoothstep(0.0, 1.0, clamp(5.0 * (fract(dot(h, vec3(0.299, 0.587, 0.114))) * uGlint[0].y + ndv - 0.8), 0.0, 1.0));
      float b = max(0.0, (fract(4.14159298 * dot(normalize(h * 2.0 - 1.0), vObj)) - 0.5) * 2.0);
      return b * b * (3.0 - 2.0 * b) * a;
    }
    float fakeGlint(float ndv, float layer) {
      bool world = uGlint[1].y < 0.5;
      vec2 uvG = mix(vUv, vUv1, clamp(uGlint[1].y - 1.0, 0.0, 1.0));
      vec3 p = world ? vObjPos.yzx : vec3(1.0, uvG.y, uvG.x);
      vec3 area = cross(dFdx(p.yzx), dFdy(p.zxy));
      float s = max(uGlint[0].z, 0.0) * (world ? 75.0 : 128.0);
      float lod = log2(max(1.0, s * s * s * s * dot(area, area))) * 0.25;
      float lf = floor(lod), lr = lod - lf;
      p *= s * exp2(-lf);
      vec3 vObj = normalize(vCamObj - vObjPos);
      float drop = (uGlint[0].w - 1.0) * 2.85714293;
      float g = glintCell(floor(p) + lf * 137.0, 1.0 + (1.0 - lr) * drop, vObj, ndv)
        + glintCell(floor(p * 0.5) + lf * 137.0 + 137.0, 1.0 + lr * drop, vObj, ndv);
      float t = clamp(-vView.z / max(uGlint[1].x, 1e-4), 0.0, 1.0);
      g *= 1.0 - t * t * (3.0 - 2.0 * t);
      return g * (1.0 + uGlint[1].z * (uGlint[1].w * (1.0 - 2.0 * layer) + layer - 1.0));
    }
    // Retail HGRP Lit interior parallax: refract the view ray through the
    // normal-mapped surface, express it in the tangent frame, offset the room
    // map by -t.xy / (t.z + 0.42) * depth and fog the empty (low alpha) texels
    // toward the depth colour. The albedo is then lerp(albedo * room, albedo, alpha).
    vec3 interiorRoom(vec3 gN, vec3 nN, vec3 v) {
      vec2 uvI = mix(vUv, vUv1, uInt[0].y);
      vec3 T = perturbViewNormal(gN, vView, uvI, vec3(1.0, 0.0, 0.0));
      vec3 B = perturbViewNormal(gN, vView, uvI, vec3(0.0, 1.0, 0.0));
      vec3 r = -refract(-v, nN, uInt[1].x);
      vec3 t = vec3(dot(T, r), dot(B, r), dot(gN, r));
      t = dot(t, t) > 1e-12 ? normalize(t) : vec3(0.0);
      vec2 uv = uvI * uInt[1].y - t.xy / (t.z + 0.42) * uInt[1].z;
      vec4 room = textureLod(uStroke, uv, uInt[1].w * 10.0);
      return mix(srgbToLinear(room.rgb), uInt[2].rgb, (1.0 - room.a) * clamp(5.0 * uInt[2].w * uInt[1].z, 0.0, 1.0));
    }
    // Retail HGRP Lit fake volume: the refracted view ray in the tangent frame
    // of uv0/uv1, or of object XZ for UV set 2 (retail world XZ with the world
    // (x, z, y) ray, matched here for level surfaces only).
    vec3 fakeVolumeRay(vec3 gN, vec3 nN, vec3 v, float uvSet, out vec2 uvF) {
      uvF = uvSet > 1.5 ? vObjPos.xz : mix(vUv, vUv1, uvSet);
      vec3 T = perturbViewNormal(gN, vView, uvF, vec3(1.0, 0.0, 0.0));
      vec3 B = perturbViewNormal(gN, vView, uvF, vec3(0.0, 1.0, 0.0));
      vec3 r = refract(-v, nN, uFv[0].y);
      vec3 t = vec3(dot(T, r), dot(B, r), dot(gN, r));
      return dot(t, t) > 1e-12 ? normalize(t) : vec3(0.0, 0.0, -1.0);
    }
    // A retail linear parallax search over one mask channel: start at
    // (uv + depth * t.xy / |t.z|) * tiling, step -heightScale * t.xy / |t.z| / n
    // until the height drops below the layer, then interpolate the last pair.
    float fakeVolumePom(vec2 uvF, vec3 t, vec4 c, vec4 ch) {
      float tz = max(abs(t.z), 1e-4);
      vec2 uv = (uvF + c.y * t.xy / tz) * c.w;
      float rn = max(1.0, min(5.0, floor(c.z)));
      vec2 stepUv = -c.x * t.xy / tz / rn;
      float prev = dot(texture(uStroke, uv), ch), cur = prev, layer = 0.0;
      for (int i = 0; i <= 5; ++i) {
        if (float(i) > rn) break;
        uv += stepUv;
        prev = cur;
        cur = dot(textureLod(uStroke, uv, 0.0), ch);
        layer += 1.0 / rn;
        if (cur < layer) break;
      }
      float ratio = (layer - cur) / (prev - cur + 1.0 / rn);
      return dot(texture(uStroke, uv - ratio * stepUv), ch);
    }
    // The crack layer (cone-step march over mask x height / y cone ratio, or
    // the parallax search over mask x when uFv[7].w is on) over the optional
    // dust layer (mask w) over the optional scattered refraction layer (mask z
    // parallax search). Returns the albedo multiplier.
    vec3 fakeVolume(vec3 gN, vec3 nN, vec3 v, float a) {
      vec2 uvF;
      vec3 t = fakeVolumeRay(gN, nN, v, uFv[2].w, uvF);
      float crack;
      if (uFv[7].w > 0.5) {
        crack = fakeVolumePom(uvF, t, uFv[1], vec4(1.0, 0.0, 0.0, 0.0));
      } else {
        float tz = max(abs(t.z), 1e-4);
        vec2 uv = (uvF + uFv[1].y * t.xy / tz) * uFv[1].w;
        vec3 d = normalize(vec3(t.xy, -t.z / max(uFv[1].x, 1e-4)));
        float horiz = sqrt(max(1.0 - d.z * d.z, 0.0));
        int n = int(min(5.0, floor(uFv[1].z)));
        float s = 0.0;
        for (int i = 0; i < 5; ++i) {
          if (i >= n) break;
          vec2 m = textureLod(uStroke, uv + s * d.xy, 0.0).xy;
          s += ((1.0 - d.z * s) - m.x) / (horiz / max(m.y * m.y, 1e-6) + d.z);
        }
        crack = texture(uStroke, uv + d.xy * s).x;
      }
      vec3 under = vec3(0.0);
      if (uFv[6].w > 0.5) {
        vec3 tr = fakeVolumeRay(gN, nN, v, uFv[5].w, uvF);
        float h = fakeVolumePom(uvF, tr, uFv[4], vec4(0.0, 0.0, 1.0, 0.0));
        vec3 ext = exp(-uFv[7].rgb * (uFv[4].y * (1.0 - h) / max(abs(tr.z), 1e-4)));
        under = mix(uFv[6].rgb, uFv[5].rgb * h, ext);
      }
      if (uFv[8].w > 0.5) {
        vec3 td = fakeVolumeRay(gN, nN, v, uFv[8].z, uvF);
        float dust = texture(uStroke, (uvF + uFv[8].x * td.xy / max(abs(td.z), 1e-4)) * uFv[8].y).w;
        under = uFv[9].rgb * dust + (1.0 - dust) * under;
      }
      vec3 vol = uFv[2].rgb * crack + (1.0 - crack) * under;
      float fres = pow(max(clamp(dot(v, nN), 0.0, 1.0), 6.10351562e-05), uFv[0].z);
      return vol * (1.0 - a) * fres + uFv[3].rgb + a;
    }
    // Retail LitEffect: ray-march _ParallaxMap.x below the surface along the
    // tangent-space view ray, then tint the hit with _ParallaxNoiseMap.y.
    vec3 parallaxGlow(vec3 gN, vec3 v, float baseAlpha, vec4 nmTex, vec4 mro) {
      // _ParallaxMaskChannel: BaseColorA, NormalMapB, NormalMapA, MROA.
      float m = uPxCfg.y > 0.5 ? texture(uFaceSdf, vUv1).x
        : uPxB.y < 0.5 ? baseAlpha : uPxB.y < 1.5 ? nmTex.b : uPxB.y < 2.5 ? nmTex.a : mro.a;
      if (m <= 0.01) return vec3(0.0);
      vec2 uvp = mix(vUv, vUv1, uPxB.z);
      vec3 T = perturbViewNormal(gN, vView, uvp, vec3(1.0, 0.0, 0.0));
      vec3 B = perturbViewNormal(gN, vView, uvp, vec3(0.0, 1.0, 0.0));
      vec3 t = normalize(vec3(dot(v, T), dot(v, B), dot(v, gN)));
      float count = clamp(uPxA.y, 1.0, 20.0);
      float stepSize = 1.0 / count;
      vec2 stepOff = -uPxA.x * t.xy / (t.z + 0.42) / max(0.001, t.z) * stepSize;
      vec2 base = uvp * uPxA.z;
      vec2 gx = dFdx(base), gy = dFdy(base);
      float layer = 1.0 - stepSize;
      vec2 acc = stepOff;
      float h = textureGrad(uSpecRamp, base + acc, gx, gy).x;
      float prevH = textureGrad(uSpecRamp, base, gx, gy).x;
      float prevLayer = 1.0;
      vec2 prevAcc = vec2(0.0);
      for (int i = 0; i < 20; i++) {
        if (float(i) >= count - 1.0 || layer < h) break;
        prevH = h; prevLayer = layer; prevAcc = acc;
        layer -= stepSize; acc += stepOff;
        h = textureGrad(uSpecRamp, base + acc, gx, gy).x;
      }
      float den = (prevH - h) + layer - prevLayer;
      float w = abs(den) > 1e-5 ? clamp((prevH - prevLayer) / den, 0.0, 1.0) : 0.0;
      vec2 hit = prevAcc + stepOff * w;
      vec2 nuv = (uvp + hit) * uPxA.w;
      float noise = textureGrad(uSkinLut, nuv, dFdx(uvp) * uPxA.w, dFdy(uvp) * uPxA.w).y;
      vec3 col = mix(uPxDark, uPxColor, noise);
      col *= m * m * pow(max(0.001, clamp(dot(v, gN), 0.0, 1.0)), floor(uPxB.x));
      return min(col * uPxB.w, vec3(1000.0));
    }

    // Retail CharacterNPR: march _ParallaxTex.x along the tangent-space view
    // ray and add the refined height times _ParallaxColor to the indirect term.
    vec3 characterParallax(vec3 gN, vec3 v, float baseAlpha) {
      vec3 T = perturbViewNormal(gN, vView, vUv, vec3(1.0, 0.0, 0.0));
      vec3 B = perturbViewNormal(gN, vView, vUv, vec3(0.0, 1.0, 0.0));
      vec3 t = normalize(vec3(dot(v, T), dot(v, B), dot(v, gN)));
      float count = clamp(uCpx[0].x, 1.0, 20.0);
      float stepSize = 1.0 / count;
      vec2 stepOff = t.xy / max(t.z, 0.001) * -uCpx[0].y * stepSize;
      vec2 base = vUv * uCpx[2].xy + uCpx[2].zw;
      vec2 gx = dFdx(base), gy = dFdy(base);
      float layer = 1.0 - stepSize;
      vec2 off = stepOff;
      vec2 prevOff = vec2(0.0);
      float prevH = 0.0, prevLayer = 1.0, hit = 0.0;
      bool found = false;
      for (int i = 0; i < 21; i++) {
        if (float(i) >= count + 1.0) break;
        float h = textureGrad(uLayerBaseTex, base + off, gx, gy).x;
        if (h > layer) { hit = h; found = true; break; }
        prevOff = off; prevH = h; prevLayer = layer;
        layer -= stepSize; off += stepOff;
      }
      if (!found) hit = prevH;
      float den = (prevH - hit) + layer - prevLayer;
      float w = abs(den) > 1e-6 ? (prevH - prevLayer) / den : 0.0;
      float height = textureGrad(uLayerBaseTex, base + prevOff + stepOff * w, gx, gy).x;
      return uCpx[1].rgb * height * baseAlpha * (1.0 - uCpx[1].w + baseAlpha * uCpx[1].w);
    }

    // HGRP scenery / prop / foliage PBR under the studio rig.
    vec3 sceneryPbr(vec3 albedo, vec3 n, vec3 v, float metal, float rough, float ao, vec3 scatter) {
      vec3 l = normalize(vec3(0.45, 0.62, 0.64));
      vec3 fillDir = normalize(vec3(-0.62, 0.18, 0.44));
      vec3 h = normalize(l + v);
      float nl = max(dot(n, l), 0.0);
      float nv = clamp(abs(dot(n, v)), 1e-3, 1.0);
      float nh = max(dot(n, h), 0.0);
      float vh = max(dot(v, h), 0.0);
      vec3 diffuseColor = albedo * (1.0 - metal);
      vec3 f0 = mix(vec3(0.04), albedo, metal);
      vec3 f = f0 + (1.0 - f0) * pow(1.0 - vh, 5.0);
      vec3 direct = ((diffuseColor / 3.14159265) * (1.0 - f) + f * ggxSpec(nh, nv, max(nl, 1e-3), rough))
        * nl * vec3(2.65, 2.56, 2.42);
      float fillNl = max(dot(n, fillDir), 0.0);
      vec3 fillLight = (diffuseColor / 3.14159265) * fillNl * vec3(0.48, 0.56, 0.68) * ao;
      vec3 hemi = mix(vec3(0.22, 0.21, 0.20), vec3(0.48, 0.54, 0.64), n.y * 0.5 + 0.5);
      vec3 ambient = diffuseColor * hemi * multiBounceAo(ao, diffuseColor);
      // Preview the material's indirect scatter tint under studio light.
      ambient += diffuseColor * hemi * ao * scatter;
      float specOcc = clamp(pow(nv + ao, exp2(-16.0 * rough - 1.0)) - 1.0 + ao, 0.0, 1.0);
      vec3 envSpec = envRadiance(n, v, rough) * envBrdf(f0, rough, nv) * specOcc;
      return direct + fillLight + ambient + envSpec;
    }

    vec3 gameShade(vec3 albedo, vec3 n, vec3 v, vec4 mask, vec4 detail, float detailWeight) {
      vec3 l = normalize(vec3(0.45, 0.62, 0.64));
      vec3 fillDir = normalize(vec3(-0.62, 0.18, 0.44));
      vec3 h = normalize(l + v);
      float nlRaw = dot(n, l);
      float nl = max(nlRaw, 0.0);
      float nv = clamp(abs(dot(n, v)), 1e-3, 1.0);
      float nh = max(dot(n, h), 0.0);
      float vh = max(dot(v, h), 0.0);

      if (uShading < 1.5) {
        // CharacterNPR without _DiffRampMap. Retail _METALLICSPECGLOSSMAP reads
        // the map raw (R metallic, G specular scale, B occlusion, A
        // smoothness); without it _Metallic, _Specular and _Smoothness apply.
        float metal = clamp(uHasMask > 0.5 ? mask.r : uPbrA.x, 0.0, 1.0);
        float rough = clamp(1.0 - (uHasMask > 0.5 ? mask.a : uPbrA.y), 0.045, 1.0);
        float ao = uHasMask > 0.5 ? mask.b : 1.0;
        float specScale = uHasMask > 0.5 ? mask.g : uNprSpec;
        vec3 diffuseColor = albedo * (1.0 - metal);
        vec3 f0 = mix(vec3(0.04 * specScale), albedo, metal);
        vec3 f = f0 + (1.0 - f0) * pow(1.0 - vh, 5.0);
        float wrapLit = smoothstep(-0.10, 0.30, nlRaw);
        vec3 direct = ((diffuseColor / 3.14159265) * (1.0 - f) * wrapLit + f * ggxSpec(nh, nv, max(nl, 0.02), rough) * nl)
          * vec3(2.55, 2.48, 2.38);
        float fillNl = max(dot(n, fillDir), 0.0);
        vec3 fillLight = (diffuseColor / 3.14159265) * fillNl * vec3(0.55, 0.64, 0.78) * ao;
        vec3 hemi = mix(vec3(0.20, 0.19, 0.21), vec3(0.46, 0.52, 0.62), n.y * 0.5 + 0.5);
        vec3 ambient = diffuseColor * hemi * multiBounceAo(ao, diffuseColor);
        float specOcc = clamp(pow(nv + ao, exp2(-16.0 * rough - 1.0)) - 1.0 + ao, 0.0, 1.0);
        vec3 envSpec = envRadiance(n, v, rough) * envBrdf(f0, rough, nv) * specOcc;
        float rim = smoothstep(0.70, 1.0, 1.0 - nv) * 0.10 * ao;
        if (uCoat[0].x > 0.5) {
          vec3 fc, coatEnv;
          vec3 coat = coatLobe(n, v, h, false, fc, coatEnv);
          direct = ((diffuseColor / 3.14159265) * (1.0 - f) * wrapLit * mix(vec3(1.0), 1.0 - fc, gCoatMask)
            + f * ggxSpec(nh, nv, max(nl, 0.02), rough) * nl * (1.0 - fc) * (1.0 - fc) + coat * nl)
            * vec3(2.55, 2.48, 2.38);
          envSpec += coatEnv * specOcc;
        }
        return direct + fillLight + ambient + envSpec + albedo * rim;
      }

      // HGRP scenery / prop / foliage PBR:
      float metal = mask.r;
      float ao = mix(1.0, mask.b, uPbrB.x) * gAoMul;
      float rough = clamp(gRoughDirect > 0.5 ? mask.g : mix(uPbrA.z, uPbrA.w, mask.g), 0.045, 1.0);
      if (detailWeight > 0.0) {
        float strength = detailWeight * uDetailParams.w;
        rough = clamp(mix(rough, mix(detail.a, detail.b, uDetailParams.x), strength), 0.045, 1.0);
        ao *= mix(1.0, detail.a, strength * uDetailParams.x);
      }
      return sceneryPbr(albedo, n, v, metal, rough, ao, uScatter);
    }

    vec4 puppetColor() {
      vec4 P0 = uPup[0], P1 = uPup[1];
      float e = P1.z;
      vec3 c;
      float p = 0.0;
      if (P0.x > 1.5) {
        vec2 q = vUv1 * uPup[5].xy;
        float x = cos(q.y * 2.5) * 0.6 + q.x;
        float y = cos(x * 1.5) * 0.6 + q.y;
        x = cos(y * 5.0) * 0.3 + x;
        y = cos(x * 3.0) * 0.3 + y;
        x = cos(y * 7.5) * 0.2 + x;
        y = cos(x * 4.5) * 0.2 + y;
        x = cos(y * 10.0) * 0.15 + x;
        y = cos(x * 6.0) * 0.15 + y;
        float line = min(1.0, 0.1 / max(abs(sin(-x - y)), 1e-4));
        c = mix(uPup[2].rgb, uPup[3].rgb, clamp(line / e, 0.0, 1.0) * uPup[3].w);
        if (e != 1.0) c = mix(c, uPup[4].rgb, clamp((line - e) / (1.0 - e), 0.0, 1.0) * uPup[4].w);
      } else {
        vec3 pat = texture(uHighlight, vUv1 * uPup[5].xy + uPup[5].zw).rgb;
        p = pat.r;
        c = mix(uPup[2].rgb, uPup[3].rgb, clamp(p / e, 0.0, 1.0));
        if (e != 1.0) c = mix(c, uPup[4].rgb, clamp((p - e) / (1.0 - e), 0.0, 1.0));
        if (P1.w > 0.5) c = srgbToLinear(pat);
      }
      return vec4(c, p);
    }

    void main() {
      vec3 geomN = normalize(vNormal);
      if (!gl_FrontFacing) geomN = -geomN;
      gGeomN = geomN;
      gCoatMask = uCoat[0].x > 0.5 ? texture(uFaceMask, mix(vUv, vUv1, uUvSets.x) * uUvTransform.xy + uUvTransform.zw).r : 0.0;
      if (uSilk[3].y > 0.5) gSilkMask = texture(uLayerMaskTex, mix(vUv, vUv1, uUvSets.x) * uUvTransform.xy + uUvTransform.zw);
      vec3 v = normalize(-vView);
      vec2 uv = mix(vUv, vUv1, uUvSets.x) * uUvTransform.xy + uUvTransform.zw;
      if (uInspection > 0.5) uv = mix(uv, clamp(abs(uv), 0.0, 1.0), uMirrorOnce);

      vec4 texel = uHasTexture > 0.5 ? texture(uTexture, uv) : vec4(1.0);
      vec2 pbrUv = mix(vUv, vUv1, uUvSets.y) * uNormalSt.xy + uNormalSt.zw;
      vec4 nmTex = uHasNormal > 0.5 ? texture(uNormalTexture, pbrUv) : vec4(0.5, 0.5, 1.0, 1.0);
      vec4 maskTex = uHasMask > 0.5 ? texture(uMaskTexture, pbrUv) : vec4(0.0, 0.35, 1.0, 0.4);
      vec2 emUv = mix(vUv, vUv1, uUvSets.z) * uEmissionSt.xy + uEmissionSt.zw;
      vec4 emTex = uHasEmissionTexture > 0.5 ? texture(uEmissionTexture, emUv) : vec4(1.0);

      if (uHasTexture > 0.5 && uInspection > 0.5) {
        vec3 inspected = texel.rgb;
        if (uChannel > 0.5 && uChannel < 1.5) inspected = vec3(texel.r);
        else if (uChannel < 2.5 && uChannel > 1.5) inspected = vec3(texel.g);
        else if (uChannel < 3.5 && uChannel > 2.5) inspected = vec3(texel.b);
        else if (uChannel > 3.5) inspected = vec3(texel.a);
        outColor = vec4(inspected, 1.0);
        return;
      }

      if (uFlatColor.w > 0.0) {
        vec3 flatRgb = uFlatColor.rgb;
        outColor = vec4(uPbrC.y > 0.5 ? flatRgb : toSrgb(acesModified(flatRgb)), uFlatColor.w);
        return;
      }

      if (uOverlay.x > 0.5) {
        // Blend Zero SrcColor: this value multiplies the colour already drawn.
        vec4 sh = texel;
        vec3 shRgb = mix(sh.rgb, vec3(1.0), uOverlay.y);
        float shA = mix(sh.a, sh.r, uOverlay.y);
        float w = shA * uTint.a * uTint.a;
        // Unity linear space: _BaseColor and the colour map arrive linear.
        vec3 factor = clamp(1.0 + w * (srgbToLinear(shRgb) * srgbToLinear(uTint.rgb) - 1.0), 0.0, 1.0);
        // The HDR target is linear radiance; the LDR canvas is display-encoded,
        // where a linear product is approximately a product of 1/2.2 powers.
        outColor = vec4(uPbrC.y > 0.5 ? factor : pow(factor, vec3(1.0 / 2.2)), 1.0);
        return;
      }

      if (uV2A.x > 4.5) {
        // HGRP/ErosionDynamic "Erosion" pass (published "erosion" with dyn, see
        // index.py _erosion_dynamic), at time 0 with the world-space scan glow off.
        // Maps: nro 9, metal mix 10, noise 11, detail 12, flow ramp 13, colour LUT 14,
        // matcap normal 15. uEroC = base, noise tint, flow top, flow bottom, ripple
        // top, ripple bottom; uEroP[9..11] = _RippleConfig0..2 (object xyz, radius).
        vec4 P0 = uEroP[0], P1 = uEroP[1], P2 = uEroP[2], P3 = uEroP[3], P4 = uEroP[4];
        vec4 P5 = uEroP[5], P6 = uEroP[6], P7 = uEroP[7], P8 = uEroP[8];
        vec2 uv = vUv;
        vec4 mixT = texture(uSkinLut, uv);
        float mx = mixT.x;
        float e = clamp(1.0 - mx, 0.0, 1.0);
        vec3 on = normalize(vObjNormal);
        // Concentric ripples around up to three object-space centres.
        float rw = P6.y, period = 2.0 * rw;
        float inner = rw * (1.0 - P7.x);
        float span = max(0.01, period - inner);
        vec3 ripCol = vec3(0.0), ripN = vec3(0.0);
        for (int i = 0; i < 3; i++) {
          vec4 c = uEroP[9 + i];
          vec3 dlt = c.xyz - vObjPos;
          float d = length(dlt) * 0.5;
          float q = d / max(c.w, 1e-4);
          float ph = mixT.y * P6.z * q;
          float a = period - (ph - floor(ph / period) * period);
          float x = d - floor((d - a) / period) * period;
          float ring = abs(clamp(x - inner, 0.0, 1.0) - a - inner - span * 0.5) / span;
          ring = ring * ring * ring;
          float fade = 1.0 - clamp(q, 0.0, 1.0);
          ripCol += mix(uEroC[4], uEroC[5], vec3(fade + P6.w)) * (ring * fade);
          ripN += mix(on, normalize((dlt - on * dot(dlt, on)) * ring + on * 0.01), fade);
        }
        ripN = normalize(ripN);
        vec3 T = perturbViewNormal(geomN, vView, uv, vec3(1.0, 0.0, 0.0));
        vec3 B = perturbViewNormal(geomN, vView, uv, vec3(0.0, 1.0, 0.0));
        vec4 nro = texture(uSpecRamp, uv * P0.x);
        vec3 bn = nro.xyz * 2.0 - 1.0;
        vec3 tn = vec3(bn.xy * (P0.y * mx), bn.z);
        vec3 noiseCol = vec3(0.0);
        if (P8.x > 0.5) {
          vec3 tv = normalize(vec3(dot(v, T), dot(v, B), dot(v, geomN)));
          vec2 off = tv.xy / (tv.z + 0.42) / max(tv.z, 0.001) * -P1.y;
          float h0 = texture(uFaceSdf, uv + off).x;
          vec3 col = srgbToLinear(texture(uFaceSdf, (uv + off / (1.0 + h0)) * P1.x).rgb);
          vec3 grey = vec3((col.r + col.g + col.b) / 3.0);
          col = mix(col, grey + (col - grey) * e, P2.x);
          float fade = max(0.001, 1.0 - clamp(length(vView) / max(P2.y, 1e-4), 0.0, 1.0));
          noiseCol = mix(col * uEroC[1], col, e) * max(dot(geomN, v), P1.z) * fade;
        }
        float k = clamp(pow(mx - 0.2, 3.0), 0.0, 1.0);
        float mz = max(0.1, mixT.z);
        vec3 ramp = vec3(0.0);
        if (P8.z > 0.5) {
          float y = vObjPos.y + ripCol.x * 0.2;
          vec3 rc = srgbToLinear(texture(uHighlight, vec2(y * P4.z + mixT.w * P4.w + P5.x, 0.5)).rgb);
          float t = clamp(P5.y / (abs(y) < 1e-6 ? 1e-6 : y), 0.0, 1.0);
          float sm = t * t * (3.0 - 2.0 * t);
          vec3 grey = vec3((rc.r + rc.g + rc.b) / 3.0);
          ramp = (grey + (rc - grey) * sm) * mix(uEroC[3], uEroC[2], 1.0 - sm);
        }
        if (P8.w > 0.5) {
          vec4 m = texture(uMatcap, (geomN.xy * 0.5 + 0.5) * P4.y * 0.01);
          vec2 mxy = vec2(m.x * m.w, m.y) * 2.0 - 1.0;
          float ms = clamp(e + P4.x, 0.0, 1.0) * P3.w * (mx + 0.1) * clamp(e - 0.1, 0.0, 1.0);
          tn += vec3(mxy * ms, sqrt(1.0 - clamp(dot(mxy, mxy), 0.0, 1.0)));
        }
        float detailA = 1.0;
        if (P8.y > 0.5) {
          vec4 d = texture(uFaceMask, uv * P0.z + ripCol.xz + ripN.xz * 0.1);
          detailA = d.w;
          vec2 dxy = vec2(d.x * d.w, d.y) * 2.0 - 1.0;
          tn += vec3(dxy * (clamp(1.0 - e - P4.x, 0.0, 1.0) * P0.w * 5.0), sqrt(1.0 - clamp(dot(dxy, dxy), 0.0, 1.0)));
        }
        tn = normalize(tn);
        vec3 en = normalize(T * tn.x + B * tn.y + geomN * tn.z);
        vec3 lut = srgbToLinear(texture(uStroke, vec2(e, 0.5)).rgb) * uEroC[0];
        vec3 albedo = lut + noiseCol * k + clamp(ripCol * mz, 0.0, 1.0) * mixT.z + ramp * P5.z * nro.w;
        vec3 emission = noiseCol * P1.w * k * 10.0;
        float rough = clamp(P2.z + mx * (1.0 - P2.z) + ripCol.x * mz * mixT.z
          - length(ramp) * P5.w * clamp(nro.w + P6.x, 0.0, 1.0), 0.0, 1.0);
        rough = clamp(mix(rough, rough * detailA, P2.w), 0.045, 1.0);
        float metallic = P3.x * clamp(e + P3.y, 0.0, 1.0);
        float ao = (1.0 - P3.z) + mixT.y * P3.z;
        vec3 rgb = sceneryPbr(albedo, en, v, metallic, rough, ao, vec3(0.0)) + emission;
        outColor = vec4(uPbrC.y > 0.5 ? rgb : toSrgb(acesModified(rgb)), 1.0);
        return;
      }
      if (uV2A.x > 3.5) {
        // HGRP/Erosion "Erosion" pass (published "erosion", see index.py _erosion).
        // Maps: nro unit 9, metal mix 10, noise pattern 11, detail normal 12, flow ramp 13.
        vec4 P0 = uEroP[0], P1 = uEroP[1], P2 = uEroP[2], P3 = uEroP[3], P4 = uEroP[4], P5 = uEroP[5];
        vec2 uv = vUv;
        vec4 nro = texture(uSpecRamp, uv * P0.x);
        vec4 mixT = texture(uSkinLut, uv);
        float metal = clamp(1.0 - mixT.x, 0.0, 1.0);
        vec3 T = perturbViewNormal(geomN, vView, uv, vec3(1.0, 0.0, 0.0));
        vec3 B = perturbViewNormal(geomN, vView, uv, vec3(0.0, 1.0, 0.0));
        vec3 noiseCol = vec3(0.0);
        if (P5.y > 0.5) {
          // The retail march count is min(1, 20): one step, whose interpolated
          // hit reduces to offset / (1 + height at the full offset).
          vec3 tv = normalize(vec3(dot(v, T), dot(v, B), dot(v, geomN)));
          vec2 off = tv.xy / (tv.z + 0.42) / max(tv.z, 0.001) * -P1.y;
          float h0 = texture(uFaceSdf, uv + off).x;
          vec2 nuv = (uv + off / (1.0 + h0)) * P1.x;
          float fade = max(0.001, 1.0 - clamp(length(vView) / max(P5.x, 1e-4), 0.0, 1.0));
          noiseCol = srgbToLinear(texture(uFaceSdf, nuv).rgb) * uEroC[2] * nro.w
            * max(dot(geomN, v), P1.z) * fade;
        }
        vec2 n1 = nro.xy * 2.0 - 1.0;
        vec3 tn = vec3(n1 * P0.y, sqrt(1.0 - clamp(dot(n1, n1), 0.0, 1.0)));
        float detailA = 0.0;
        if (P5.z > 0.5) {
          vec4 d = texture(uFaceMask, uv * P0.z);
          detailA = d.w;
          vec2 n2 = vec2(d.x * d.w, d.y) * 2.0 - 1.0;
          tn = vec3(tn.xy + n2 * P0.w, tn.z + sqrt(1.0 - clamp(dot(n2, n2), 0.0, 1.0)));
        }
        tn = normalize(tn);
        tn.y = mix(tn.y, 0.0, metal);
        vec3 en = normalize(T * tn.x + B * tn.y + geomN * tn.z);
        vec3 ramp = vec3(0.0);
        if (P5.w > 0.5) {
          float y = vObjPos.y;
          float u = y * P3.x + mixT.y * P3.y + P3.z;
          float t = clamp(P3.w / (abs(y) < 1e-6 ? 1e-6 : y), 0.0, 1.0);
          vec3 flow = mix(uEroC[5], uEroC[4], 1.0 - t * t * (3.0 - 2.0 * t));
          ramp = srgbToLinear(texture(uHighlight, vec2(u, 0.5)).rgb) * flow;
        }
        vec3 albedo = mix(uEroC[0] + noiseCol + uEroC[3] * metal, uEroC[1], metal) + ramp * P4.x * mixT.z;
        vec3 emission = noiseCol * P1.w + ramp * P4.y * (1.0 - mixT.z);
        float metallic = clamp(P2.z * (metal - P2.w), 0.0, 1.0);
        float ao = (1.0 - P4.w) + mixT.y * P4.w;
        float rough = clamp(mix(mix(P2.x * mixT.w, detailA, P2.y), 0.01, metal) - length(ramp) * P4.z, 0.045, 1.0);
        vec3 rgb = sceneryPbr(albedo, en, v, metallic, rough, ao, vec3(0.0)) + emission;
        outColor = vec4(uPbrC.y > 0.5 ? rgb : toSrgb(acesModified(rgb)), 1.0);
        return;
      }
      if (uV2A.x > 2.5) {
        // HGRP/CharacterNPR_ProxyLod ForwardLit (published "proxy"): untextured
        // height gradient plus a root-faded rim, no N.L term. uV2Tint = linear
        // _BaseColor, uV2BlendTint = (linear _TintColor, _TintSplit), uV2FresColor
        // = linear _FresnelColor, uV2Fres = (_FresnelPower, _FresnelRootFade).
        float h = vUv.y;
        vec4 alb = mix(uV2Tint, uV2BlendTint, pow(max(h, 0.0), uV2BlendTint.w));
        float s = clamp(h - 0.5, 0.0, 1.0);
        float rim = pow(max(1.0 - clamp(dot(v, geomN), 0.0, 1.0), 1e-6), uV2Fres.x * (1.0 - 1.5 * s));
        rim *= smoothstep(0.0, 1.0, clamp(4.0 * (h - uV2Fres.y), 0.0, 1.0));
        vec3 rgb = alb.rgb + uV2FresColor.rgb * rim;
        outColor = vec4(uPbrC.y > 0.5 ? rgb : toSrgb(acesModified(rgb)), 1.0);
        return;
      }
      if (uV2A.x > 1.5) {
        // HGRP/Effect/VFXIce ForwardOnly (published "ice"): uV2Opt = (NRE map,
        // dissolve map, _UseDissolve, _DissolveScheduleOffset), uV2BlendTint =
        // (linear _EmmissiveColor, _NormalScale); main slot 0, dissolve 1, NRE 3.
        vec4 mainT = texture(uTexture, vfx2Uv(0, vec2(0.0)));
        vec4 nre = uV2Opt.x > 0.5 ? texture(uLayerBumpTex, vfx2Uv(3, vec2(0.0))) : vec4(0.5, 0.5, 0.0, 0.0);
        vec2 nxy = nre.xy * 2.0 - 1.0;
        nxy = mix(nxy, vec2(0.0), vec2(lessThan(abs(nxy), vec2(0.012))));
        vec3 tn = vec3(nxy, max(0.00048828125, sqrt(max(0.0, 1.0 - dot(nxy, nxy)))));
        tn = normalize(mix(vec3(0.0, 0.0, 1.0), tn, uV2BlendTint.w));
        vec3 iceN = uV2Opt.x > 0.5 ? perturbViewNormal(geomN, vView, vfx2Uv(3, vec2(0.0)), tn) : geomN;
        float p = pow(clamp(uV2Fres.x + dot(iceN, v), 0.0, 1.0), max(uV2Fres.y, 1e-4));
        float f = uV2Fres.y > 0.0 ? mix(1.0 - p, p, uV2Fres.z) : 0.0;
        float fa = uV2Fres.y > 0.0 ? mix(1.0, f, uV2Fres.w) : 1.0;
        vec3 rgb = mix(srgbToLinear(mainT.rgb) * uV2Tint.rgb, uV2FresColor.rgb, f * uV2FresColor.a);
        rgb = clamp(rgb + uV2BlendTint.rgb * nre.a, 0.0, 1000.0);
        float src = uV2Opt.y > 0.5 ? texture(uLayerMaskTex, vfx2Uv(1, vec2(0.0))).r : mainT.a;
        float a = mix(fa, clamp(uV2Opt.w + fa * src, 0.0, 1.0), uV2Opt.z) * uV2Tint.a;
        a = clamp(a, 0.0, 1.0);
        vec3 rgbOut = uPbrC.y > 0.5 ? rgb : toSrgb(acesModified(rgb));
        outColor = vec4(rgbOut, a);
        return;
      }
      if (uFvf[0].w > 0.5) {
        // Retail HGRP/Effect/VFXFakeVolumeFog fragment. Retail marches from the
        // scene point (here the box's far face, nothing else is in the
        // preview) toward the camera through the renderer's unit cube; the
        // near face of the culling-free draw is discarded.
        vec3 q = (uFogBox * vec4(vObjPos, 1.0)).xyz;
        vec3 c = (uFogBox * vec4(vCamObj, 1.0)).xyz;
        vec3 dq = c - q;
        vec3 inv = 1.0 / (dq + vec3(equal(dq, vec3(0.0))) * 1e-7);
        vec3 tx = max((vec3(-0.5) - q) * inv, (vec3(0.5) - q) * inv);
        float sExit = min(min(tx.x, tx.y), tx.z);
        if (sExit < 1e-3) discard;
        vec3 dir = normalize(dq);
        float lw = min(sExit, 1.0) * length(vCamObj - vObjPos);
        float a = (1.0 - exp2(-uFvf[1].x * lw)) * uFvf[1].y * uFvf[0].x;
        a *= clamp(1.0 - length(cross(q, dir)) / uFvf[1].w, 0.0, 1.0);
        a *= 1.0 - clamp(uFvf[2].y * (q.y - uFvf[2].x), 0.0, 1.0);
        if (uFvf[2].z < uFvf[2].w) {
          float lo = uFvf[2].z - 0.5;
          float h = clamp((q.y - lo) / (uFvf[2].w - 0.5 - lo), 0.0, 1.0);
          a *= 1.0 - h * h * (3.0 - 2.0 * h);
        }
        a *= uFvf[1].z;
        a *= mix(clamp(lw / uFvf[3].x, 0.0, 1.0), 1.0, uFvf[3].y);
        a = clamp(a, 0.0, 1.0);
        vec3 fogRgb = uFvf[4].rgb;
        outColor = vec4((uPbrC.y > 0.5 ? fogRgb : toSrgb(acesModified(fogRgb))) * a, a);
        return;
      }
      if (uVlb[0].x > 0.5) {
        // Retail VLB fragment (DXBC, VLB_DEPTH_BLEND) in cone space: uv.x caps,
        // uv.y the inner sheet. Scene-depth blend, the world clipping plane and
        // camera/pivot distance fades have nothing to act on in an isolated preview.
        vec3 cp = vObjPos;
        float inside = vUv.y;
        float cap = vUv.x;
        float att = (uVlb[4].w >= cap - 1e-5 ? 1.0 : 0.0) * (1.0 - inside * cap);
        vec3 apexDir = normalize(vec3(cp.xy, cp.z + uVlb[6].x));
        vec3 vd = normalize(cp - vCamObj);
        vec3 perp = normalize(-apexDir * dot(-vd, apexDir) - vd);
        float side = inside * 2.0 - 1.0;
        vec3 cn = vec3(normalize(cp.xy + vec2(1e-7, 0.0)) * uVlb[3].z * side, -uVlb[3].w * side);
        float fa = dot(cn, perp);
        float c = dot(vd, uVlb[4].xyz);
        float f = clamp(abs(c) * (dot(cn, -vd) - fa) + fa, 0.0, 1.0);
        f = f * f * (3.0 - 2.0 * f);
        float glare = mix(uVlb[1].x, uVlb[1].y, inside);
        float alphaIO = mix(uVlb[1].z, uVlb[1].w, inside);
        float fp = mix(uVlb[0].z, min(uVlb[0].z, 1.5 * (1.0 - glare)), abs(c));
        float fres = f > 0.0 ? pow(f, fp) : 0.0;
        att *= mix(mix(fres, 1.001, cap), fres, inside);
        float dist = abs(cp.z) + cp.x * uVlb[6].y + cp.y * uVlb[6].z;
        float t = clamp((dist - uVlb[5].x) / max(uVlb[5].y - uVlb[5].x, 1e-6), 0.0, 1.0);
        float s1 = min(1.0, 5.0 * (1.0 - t));
        s1 = min(1.0, s1 * s1 * (3.0 - 2.0 * s1));
        float linear = (1.0 - t) * (1.0 - t) * (1.0 + 2.0 * t);
        att *= mix(linear, s1 / (1.0 + 25.0 * t * t), uVlb[0].w);
        att *= mix(uVlb[5].w > 0.0 ? clamp(dist / uVlb[5].w, 0.0, 1.0) : 1.0, 1.0, cap);
        float g = clamp((1.0 - vd.z) * 0.5, 0.0, 1.0);
        g = g * g * (3.0 - 2.0 * g);
        att *= mix(g, 1.0 - g, inside);
        float bm = uVlb[0].y;
        vec3 rgb = uVlb[2].rgb * mix(1.0, uVlb[2].a * alphaIO, bm) * mix(1.0, att, bm);
        float a = clamp(uVlb[2].a * mix(alphaIO, 1.0, bm) * att, 0.0, 1.0);
        outColor = vec4(uPbrC.y > 0.5 ? rgb : toSrgb(acesModified(rgb)), a);
        return;
      }
      if (uV2A.x > 0.5) {
        vec4 res;
        if (uV2SC.x > 0.5) {
          // VFXBaseV2 _SAMPLE_TEXn chain: one-hot accumulators in sampling order.
          vec4 accD1 = vec4(1.0 - uV2SD[0].x);
          vec4 accD2 = vec4(1.0 - uV2SD[0].x * uV2SD[0].y);
          vec4 accW = vec4(1.0 - uV2SC.w);
          vec4 accM = vec4(1.0 - uV2SC.z);
          vec4 accB = vec4(0.0);
          vec4 accX = vec4(0.0);
          vec2 soff = vec2(0.0);
          for (int i = 0; i < 6; i++) {
            if (float(i) >= uV2SC.x) break;
            vec4 ka = uV2SK[i * 2];
            vec4 kb = uV2SK[i * 2 + 1];
            vec4 t = vfx2SampleTex(i, vfx2Uv(5 + i, soff * kb.w));
            t = mix(t, vec4(1.0, 1.0, 1.0, t.r), kb.z);
            vec4 tc = kb.z > 0.5 ? t : vec4(srgbToLinear(t.rgb), t.a);
            accD1 += t * ka.x;
            accD2 += t * ka.y;
            accW += t * ka.z;
            accM += tc * ka.w;
            accB += tc * kb.x;
            accX += t * kb.y;
            if (ka.x > 0.0) soff = vfx2Disturb(accD1, uV2SD[1]);
            if (ka.y > 0.0) soff += vfx2Disturb(accD2, uV2SD[2]);
            if (ka.z > 0.0) soff *= mix(1.0, accW.x, uV2SW.x * ka.z * uV2SW.y);
          }
          vec4 mainT = texture(uTexture, vfx2Uv(0, soff * uV2SC.y));
          mainT = mix(mainT, vec4(1.0, 1.0, 1.0, mainT.r), uV2A.y);
          mainT.rgb = uV2A.y > 0.5 ? mainT.rgb : srgbToLinear(mainT.rgb);
          res = mainT * uV2Tint * accM;
          res.rgb += accB.rgb * clamp((res.a + accB.a) * uV2BlendTint.a, 0.0, 1.0) * uV2BlendTint.rgb;
          if (uV2SDis[0].x > 0.5) {
            float wd = uV2SW.x * uV2SW.z;
            float dv = accX.x - mix(-1.0, uV2SDis[0].y * 2.02 - 1.01, 1.0 - wd + accW.x * wd);
            float edge = clamp((uV2SDis[0].w - dv) * uV2SDis[0].z, 0.0, 1.0);
            res.a *= clamp(dv * uV2SDis[0].z, 0.0, 1.0);
            res.rgb = mix(res.rgb, uV2SDis[1].rgb * edge, edge);
          }
        } else {
          vec2 off = vec2(0.0);
          if (uV2Dist.x > 0.5) {
            vec4 d = texture(uLayerBumpTex, vfx2Uv(3, vec2(0.0)));
            off = uV2Dist.y > 0.5
              ? (d.rg * 2.0 - 1.0) * uV2DistI.x
              : uV2DistI.xy * (d.r * (uV2Dist.z + 1.0) - uV2Dist.z);
          }
          vec2 relief = vec2(0.0);
          if (uV2Dec.y > 0.5) {
            // Retail decal relief march in the floor's tangent frame (uv derivatives).
            vec3 dpx = dFdx(vObjPos), dpy = dFdy(vObjPos);
            vec2 dux = dFdx(vUv), duy = dFdy(vUv);
            vec3 nRaw = cross(dpx, dpy);
            vec3 tA = cross(dpy, nRaw) * dux.x + cross(nRaw, dpx) * duy.x;
            vec3 bA = cross(dpy, nRaw) * dux.y + cross(nRaw, dpx) * duy.y;
            vec3 tN = normalize(tA), bN = normalize(bA), nN = normalize(cross(tA, bA));
            vec3 vv = normalize(vCamObj - vObjPos);
            vec3 vt = normalize(vec3(dot(vv, tN), dot(vv, bN), abs(dot(vv, nN))));
            vec2 stepUv = -uV2Dec.z * vt.xy / max(vt.z, 1e-3) / 30.0;
            vec2 base = vfx2Uv(0, vec2(0.0));
            vec2 gx = dFdx(base), gy = dFdy(base);
            vec2 cur = stepUv, prevOff = vec2(0.0);
            float layer = 0.96666667, prevLayer = 1.0, prevH = 0.0, h = 0.0;
            for (int i = 0; i < 31; i++) {
              h = textureGrad(uLayerBaseTex, base + cur, gx, gy).x;
              if (layer < h) break;
              prevOff = cur;
              prevLayer = layer;
              prevH = h;
              cur += stepUv;
              layer -= 1.0 / 30.0;
            }
            float den = prevH - h + layer - prevLayer;
            relief = stepUv * (abs(den) > 1e-6 ? (prevH - prevLayer) / den : 0.0) + prevOff;
          }
          vec4 mainT = texture(uTexture, vfx2Uv(0, off * uV2DistI.z + relief));
          mainT = mix(mainT, vec4(1.0, 1.0, 1.0, mainT.r), uV2A.y);
          mainT.rgb = uV2A.y > 0.5 ? mainT.rgb : srgbToLinear(mainT.rgb);
          vec4 tinted = mainT * uV2Tint;
          vec4 mask = vec4(1.0);
          if (uV2Opt.x > 0.5) {
            mask = texture(uLayerMaskTex, vfx2Uv(1, off * uV2Dist.w));
            mask = mix(vec4(srgbToLinear(mask.rgb), mask.a), vec4(1.0, 1.0, 1.0, mask.r), uV2Opt.y);
          }
          res = tinted * mask;
          if (uV2Opt.z > 0.5) {
            vec4 b = texture(uLayerBaseTex, vfx2Uv(2, off * uV2DistI.w));
            b = mix(vec4(srgbToLinear(b.rgb), b.a), vec4(1.0, 1.0, 1.0, b.r), uV2Opt.w);
            res.rgb += b.rgb * clamp((tinted.a * mask.a + b.a) * uV2BlendTint.a, 0.0, 1.0) * uV2BlendTint.rgb;
          }
          if (uV2Dec.y > 0.5) {
            float cm = texture(uLayerBumpTex, vfx2Uv(0, relief)).x;
            vec3 crack = uV2DecC * cm;
            vec3 noise = texture(uNormalTexture, vfx2Uv(4, relief)).rgb * uV2DecN * uV2Dec.w;
            res.rgb += cm * (noise - crack) + crack;
          }
        }
        for (int k = 0; k < 2; k++) {
          vec4 hp = uV2Hg[k * 3];
          vec4 hq = uV2Hg[k * 3 + 1];
          if (hq.z < 0.5) continue;
          // Retail band: smoothstep below top times smoothstep above down, minus invert.
          float s = max(hp.z, 1e-4);
          float lo = clamp((vObjPos.y - (hp.y + s)) / (-2.0 * s), 0.0, 1.0);
          float hi = clamp((vObjPos.y - (hp.x - s)) / (2.0 * s), 0.0, 1.0);
          float g = abs(lo * lo * (3.0 - 2.0 * lo) * hi * hi * (3.0 - 2.0 * hi) - hq.y);
          res = mix(res, uV2Hg[k * 3 + 2], g * vec4(vec3(hp.w), hq.x));
        }
        if (uV2Emis.w > 0.5) {
          res.rgb += srgbToLinear(texture(uEmissionTexture, vUv * uV2EmisSt.xy + uV2EmisSt.zw).rgb) * uV2Emis.rgb;
        }
        if (uV2Fres.y > 0.0) {
          // Retail fresnel: p = saturate(bias + N.V)^power, f = lerp(1 - p, p, flip);
          // colour lerps toward _FresnelColor by f * its alpha, alpha by _FresnelAffectOpacity.
          // _NORMAL_MAP variants perturb N with the material's own normal-map sample.
          vec3 fN = geomN;
          if (uV2Nrm.x > 0.5) {
            vec2 nuv = vfx2Uv(4, vec2(0.0));
            vec4 nt = texture(uNormalTexture, nuv);
            fN = perturbViewNormal(geomN, vView, nuv, tangentNormal(vec2(nt.r * nt.a, nt.g), uV2Nrm.y));
          }
          float p = pow(clamp(uV2Fres.x + dot(fN, v), 0.0, 1.0), uV2Fres.y);
          float f = mix(1.0 - p, p, uV2Fres.z);
          res.rgb = mix(res.rgb, uV2FresColor.rgb, f * uV2FresColor.a);
          res.a *= mix(1.0, f, uV2Fres.w);
        }
        // _ExpIntensity: retail over-threshold boost before exposure.
        res.rgb += max(res.rgb - uV2Nrm.z, vec3(0.0)) * uV2Nrm.w;
        if (uV2Lit.x > 0.5) {
          // _USE_LIGHTING on the studio rig: ambient plus key and fill Lambert (the
          // sceneryPbr diffuse terms) on the normal bent toward the model's up axis.
          vec3 ln = normalize(mix(geomN, normalize(uModelView[1].xyz), uV2Lit.y));
          float keyNl = max(dot(ln, normalize(vec3(0.45, 0.62, 0.64))), 0.0);
          float fillNl = max(dot(ln, normalize(vec3(-0.62, 0.18, 0.44))), 0.0);
          vec3 hemi = mix(vec3(0.22, 0.21, 0.20), vec3(0.48, 0.54, 0.64), ln.y * 0.5 + 0.5);
          res.rgb *= hemi + (vec3(2.65, 2.56, 2.42) * keyNl + vec3(0.48, 0.56, 0.68) * fillNl) / 3.14159265;
        }
        float a2 = clamp(res.a * uV2A.w, 0.0, 1.0);
        vec3 rgb2 = uPbrC.y > 0.5 ? res.rgb : toSrgb(acesModified(res.rgb));
        // Retail output, blended with the material's own [_SrcBlend][_DstBlend]:
        // SrcAlpha/One keeps (rgb, A); otherwise (rgb * A, A * saturate(1 - _BlendMode)),
        // so _BlendMode 1 under One/OneMinusSrcAlpha adds.
        if (uV2Out.y > 0.5) {
          // VFXDitherAlpha: the DepthOnly prepass discards against screen-space
          // interleaved-gradient noise; the ZTest Equal pass shades survivors opaque.
          float ign = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715))));
          float da = pow(a2, max(uV2Out.z, 1e-4));
          float keep = uV2Out.w >= 1.0 ? ign * da * 0.2 - (uV2Out.w - 1.0) : da - ign;
          if (keep < 1e-5) discard;
          outColor = vec4(rgb2, 1.0);
          return;
        }
        if (uV2Dec.x > 0.5) rgb2 *= a2;
        outColor = uV2Out.x > 0.5
          ? vec4(rgb2, a2)
          : vec4(rgb2 * a2, a2 * clamp(1.0 - uV2A.z, 0.0, 1.0));
        return;
      }

      // Model previews are close-ups with a normalized camera. Use the
      // near detail weight rather than game-world distance thresholds.
      vec4 detail = vec4(0.5, 0.5, 1.0, 1.0);
      float detailWeight = 0.0;
      if (uDetailBrightness >= 0.0) {
        detail = texture(uDetailTexture, mix(vUv, vUv1, uUvSets.w) * uDetailSt.xy + uDetailSt.zw);
        float source = uDetailParams.y;
        detailWeight = source < 0.5 ? 1.0 : source < 1.5 ? detail.a : source < 2.5 ? texel.a
          : uHasNormal < 0.5 ? 0.0 : source < 3.5 ? nmTex.b : nmTex.a;
      }
      vec3 n = geomN;
      vec3 specN = geomN;
      bool character = uShading == 1.0 && uHasRamp > 0.5;
      bool macro = uMacro.x > 0.5 && uShading > 1.5;
      if (uHasTexture > 0.5 && uShading > 0.5 && (uHasNormal > 0.5 || macro) && uEffect < 0.5) {
        bool split = character && uSplitScale >= 0.0;
        bool packedRaG = !split && (uShading < 1.5 || uPbrC.x < 0.5);
        vec3 tn = tangentNormal(packedRaG ? vec2(nmTex.r * nmTex.a, nmTex.g) : nmTex.rg, uPbrB.y);
        if (macro) {
          // Retail reorients the mesh-wide macro normal (uv0, no tiling) under
          // the tiled NRO normal and multiplies its W into occlusion.
          vec4 mt = texture(uHighlight, vUv);
          vec3 b = tn + vec3(0.0, 0.0, 1.0);
          vec3 d = tangentNormal(mt.rg, -uMacro.y);
          tn = b * (dot(b, d) / max(b.z, 1e-5)) - d;
          gAoMul = mix(1.0, mt.a, uMacro.z);
        }
        if (detailWeight > 0.0 && uDetailParams.z > 0.0) {
          // Reorient the detail normal onto the base tangent-space normal.
          vec3 b = tn + vec3(0.0, 0.0, 1.0);
          vec3 d = tangentNormal(detail.rg, -detailWeight * uDetailParams.z);
          tn = b * (dot(b, d) / b.z) - d;
        }
        n = perturbViewNormal(geomN, vView, pbrUv, tn);
        specN = split ? perturbViewNormal(geomN, vView, pbrUv, tangentNormal(nmTex.ba, uSplitScale)) : n;
      }

      float layCover = 0.0;
      vec4 layBase = vec4(1.0);
      vec4 layBump = vec4(0.5, 0.5, 0.85, 1.0);
      if (uLayerCfg.x > 0.5 && uShading > 1.5 && uEffect < 0.5) {
        vec2 lUv = vUv * uLayerSt.xy + uLayerSt.zw;
        layBase = texture(uLayerBaseTex, lUv);
        layBump = texture(uLayerBumpTex, lUv);
        int lsrc = int(uLayerCfg.y + 0.5);
        float rawCov = 0.0;
        if (lsrc == 0) {
          float objUp = normalize(vObjNormal).y;
          rawCov = clamp((objUp - uLayerTop.y) / max(uLayerTop.z, 1e-4), 0.0, 1.0);
        } else if (lsrc == 1) {
          rawCov = texture(uLayerMaskTex, vUv).r;
        } else if (lsrc == 2) {
          rawCov = layBump.a;
        } else if (lsrc == 3) {
          rawCov = texel.a;
        } else if (lsrc == 4) {
          rawCov = nmTex.a;
        } else {
          rawCov = 1.0;
        }
        float cv = clamp(rawCov, 0.0, 1.0);
        if (uLayerCfg.z > 1e-4) {
          vec2 wts = vec2(1.0 - cv, cv);
          vec2 hts = wts * vec2(0.5, layBase.a);
          vec2 hw = (max(vec2(0.0), hts + vec2(uLayerCfg.z) - vec2(max(hts.x, hts.y))) + vec2(1e-6)) * wts;
          layCover = hw.y / max(1e-6, hw.x + hw.y);
        } else {
          layCover = cv;
        }
        if (layCover > 1e-3) {
          vec3 layN = perturbViewNormal(geomN, vView, lUv, tangentNormal(layBump.rg, uLayerCfg.w));
          n = normalize(mix(n, layN, layCover));
        }
      }

      float key = max(dot(n, normalize(vec3(0.45, 0.6, 0.65))), 0.0);
      float fill = max(dot(n, normalize(vec3(-0.6, -0.15, 0.4))), 0.0);
      float rim = pow(1.0 - max(dot(n, v), 0.0), 3.0);
      float spec = pow(max(dot(n, normalize(normalize(vec3(0.45, 0.6, 0.65)) + v)), 0.0), 32.0);

      bool linearPipe = (uShading > 0.5 && uHasTexture > 0.5 && uEffect < 0.5) || (uPbrC.y > 0.5);
      vec3 color;
      vec3 albedoForEmissive = vec3(1.0);
      float alpha = uTint.a;

      if (uVfxCfg.x > 0.5) {
        vec4 vfxMain = uHasTexture > 0.5 ? texel : vec4(1.0);
        if (uHasTexture > 0.5 && uVfxCfg.y > 0.5) {
          vfxMain = vec4(1.0, 1.0, 1.0, vfxMain.r);
        }
        vec4 vfxMask = vec4(1.0);
        if (uVfxCfg.z > 0.5) {
          vec2 mUv = uVfxCfg.w > 0.5 ? clamp(uv, vec2(0.002), vec2(0.998)) : uv;
          vfxMask = texture(uLayerMaskTex, mUv);
          if (uVfxCfg.z > 1.5) {
            vfxMask = vec4(1.0, 1.0, 1.0, vfxMask.r);
          }
        }
        vec4 vfxTex = vfxMain * vfxMask;
        alpha = clamp(vfxTex.a * uTint.a, 0.0, 1.0);
        if (alpha < max(uAlphaClip, 0.001)) discard;
        vec3 baseLin = srgbToLinear(vfxTex.rgb);
        // Unity HDR _TintColor (>1.0) is already linear radiance; standard <=1.0 colors convert from sRGB.
        float maxTint = max(uTint.r, max(uTint.g, uTint.b));
        vec3 tintLin = maxTint > 1.001 ? clamp(uTint.rgb, vec3(0.0), vec3(32.0)) : srgbToLinear(uTint.rgb);
        color = linearPipe ? (baseLin * tintLin) : (vfxTex.rgb * clamp(uTint.rgb, vec3(0.0), vec3(4.0)));
        albedoForEmissive = baseLin * tintLin;
      } else if (uHasTexture > 0.5) {
        // Retail _TWO_BASEMAP with _AlphaMaskChannel NRO_A takes coverage from the NRO alpha.
        alpha = (uAlphaNro > 0.5 ? nmTex.a : texel.a) * uTint.a;
        vec3 uv2Tint = vec3(1.0);
        if (uUv2c[0].x > 0.5) {
          // Retail ForwardLit: alpha = mask.a x smoothstep(fade - 0.2, fade, |N.V|) x _BaseColor.a,
          // colour x lerp(root, 1, mask.g) x lerp(depth, 1, mask.b); base alpha is not the coverage.
          vec4 em = texture(uLayerBumpTex, vUv1);
          float fnv = clamp(abs(dot(geomN, v)), 0.0, 1.0);
          alpha = em.a * smoothstep(uUv2c[0].y - 0.2, uUv2c[0].y, fnv) * uTint.a;
          uv2Tint = mix(uUv2c[1].rgb, vec3(1.0), em.g) * mix(uUv2c[2].rgb, vec3(1.0), em.b);
        }
        if (uFur[0].x > 0.5 && vUv1.x > 0.0) {
          // Retail PreGBuffer fur coverage (ForwardLit then draws depth-equal). Runtime
          // contact terms stay at rest; the dither has no temporal offset here.
          float fl = vUv1.x;
          vec4 fd = uFur[0].w > 0.5 ? texture(uLayerMaskTex, vUv) : vec4(0.5, 0.5, 1.0, 0.5);
          float ft = mix(uFur[1].x, uFur[1].y, fl);
          ft = mix(ft, sqrt(ft), uFur[1].z);
          float fr = fract(sin(dot(vec2(fl), vec2(12.9898, 78.233))) * 43758.547) * 2.0 - 1.0;
          vec2 fo = mix(vec2(0.0), (fd.xy * 2.0 - 1.0) * uFur[2].y, uFur[2].x) + vec2(fr * 0.05 * uFur[2].z);
          vec2 fuv = (vUv * uUvTransform.xy + uUvTransform.zw - fo * fl) * uFur[3].x + uFur[3].yz;
          float fm = smoothstep(max(ft - 0.25, 0.0), min(ft + 0.25, 1.0), texture(uLayerBumpTex, fuv).r * fd.z);
          float fc = clamp(((1.0 - fl * fl * fl) + (dot(geomN, v) - uFur[1].w)) * (fl <= 0.01 ? 1.0 : fm), 0.0, 1.0);
          float dither = fract(52.982918 * fract(dot(floor(gl_FragCoord.xy), vec2(0.06711056, 0.00583715))));
          if (fc - dither < 0.0) discard;
          uv2Tint *= mix(vec3(1.0), uFur[4].rgb, clamp(uFur[3].w * fl * 0.5, 0.0, 1.0)) * mix(uFur[2].w, 1.0, fl);
        }
        float clipAt = uAlphaClip;
        if (uCrossCard.y >= 0.0) {
          // Retail DepthOnly: the threshold rises to 1.01 as the card turns edge-on
          // to the camera forward axis (view-space z).
          float cc = abs(normalize(vNormal).z) - uCrossCard.x;
          clipAt = mix(1.01, uAlphaClip, smoothstep(uCrossCard.y - 1.0, 1.0 - uCrossCard.y, cc));
        }
        if (alpha < clipAt) discard;
        if (linearPipe) {
          vec3 baseLin = srgbToLinear(texel.rgb);
          vec3 tintLin = srgbToLinear(uTint.rgb);
          // Retail Lit, LitEffect, Foliage and Factory GBuffer passes all write
          // lerp(saturate(BrighterScale * _BaseColor * texel), _BaseColor, TintCover).
          vec3 albedo = mix(clamp(baseLin * tintLin * uPbrB.z, 0.0, 1.0), tintLin, uPbrB.w) * uv2Tint;
          if (uAvatar > 0.5) {
            albedo = mix(
              mix(srgbToLinear(uAvatarTint), srgbToLinear(uAvatarBase), texel.g),
              srgbToLinear(uAvatarAdd),
              texel.b
            ) * texel.r;
          }
          vec4 effMask = maskTex;
          if (uPup[0].x > 0.5) {
            float s = uPup[0].y;
            float pm = uPup[0].w < 0.0 ? maskTex.g
              : smoothstep(uPup[0].w - s, uPup[0].w + s, vUv1.y) * (1.0 - smoothstep(uPup[0].z - s, uPup[0].z + s, vUv1.y));
            vec4 pc = puppetColor();
            albedo = mix(albedo, pc.rgb, pm);
            float pMetal = uPup[0].x > 1.5 ? uPup[1].x : uPup[1].x * (1.0 - pc.w);
            float pRough = uPup[0].x > 1.5 ? uPup[1].y : mix(uPup[1].y, 0.8, pc.w);
            effMask.r = mix(effMask.r, pMetal, pm);
            effMask.a = mix(effMask.a, 1.0 - pRough, pm);
          }
          if (uSfr[0].x > 0.5) {
            vec4 nz = texture(uDetailTexture, mix(vUv, vUv1, uSfr[4].y) * uSfr[3].xy + uSfr[3].zw);
            float nv = clamp((((uSfr[4].z > 0.5) ? nz.a : nz.r) - 0.5) * uSfr[4].x + 0.5, 0.0, 1.0);
            vec3 sc = uSfr[2].rgb * (uSfr[4].z > 0.5 ? nz.rgb * nv : vec3(1.0));
            float ndv = dot(uSfr[1].z > 0.5 ? n : geomN, v);
            float fr = clamp((uSfr[1].y > 0.5 ? ndv : 1.0 - ndv) + uSfr[0].w + nv * uSfr[1].w, 1e-4, 1.0);
            fr = clamp(uSfr[1].x * (pow(fr, uSfr[0].y) - uSfr[0].z) / max(1.0 - uSfr[0].z, 1e-3), 0.0, 1.0) * nv;
            albedo = mix(albedo, sc, fr);
            gSfrEmit = uSfr[2].w * fr * sc;
          }
          if (uVfx[0].x > 0.5) {
            vec4 vb = texture(uFaceMask, mix(vUv, vUv1, uVfx[0].z) * uVfx[6].xy + uVfx[6].zw);
            vec2 muv = mix(vUv, vUv1, uVfx[0].y) + uVfx[7].y * vb.r;
            vec4 vm = texture(uFaceSdf, muv * uVfx[5].xy + uVfx[5].zw);
            if (uVfx[0].w > 0.5) vm = vec4(1.0, 1.0, 1.0, vm.r);
            vec4 vc = vec4(srgbToLinear(vm.rgb), vm.a) * uVfx[1];
            float ve = vb.r - (uVfx[7].x * 2.02 - 1.01);
            float vEdge = clamp(-ve, 0.0, 1.0);
            float va = clamp(ve, 0.0, 1.0) * vc.a;
            float vw = clamp(uVfx[2].w * (uVfx[1].w * vm.a + vb.a), 0.0, 1.0);
            vec3 vcol = srgbToLinear(vb.rgb) * vw * uVfx[2].rgb + vc.rgb;
            vcol = mix(vcol, uVfx[3].rgb * vEdge * uVfx[7].w, vEdge);
            float vf = pow(clamp(uVfx[4].x + dot(uVfx[7].z > 0.5 ? n : geomN, v), 0.0, 1.0), uVfx[4].z);
            vf = mix(1.0 - vf, vf, uVfx[4].w);
            vcol = mix(vcol, uVfx[3].rgb, uVfx[3].w * vf);
            gSfrEmit += vcol * clamp(va, 0.0, 1.0) * mix(1.0, vf, uVfx[4].y);
            if (uVfx[8].x > 0.5) alpha *= va;
          }
          if (uShading > 1.5) effMask.rgb = sceneryMro(texel.a, maskTex, nmTex);
          if (uTriCfg.x > 0.5 && uShading > 1.5) {
            // Mask B, G, then R recolour albedo, roughness and metallic with
            // w = saturate((mask + offset) * (1 + scale) - scale / 2) * colour weight.
            vec3 tm = texture(uFaceMask, mix(vUv, vUv1, uTriCfg.y) * uTriSt.xy + uTriSt.zw).rgb;
            if (uTriCfg.z > 0.5) tm.r = texture(uFaceMask, mix(vUv, vUv1, uTriCfg.w) * uTriScale.w).r;
            vec3 tw = clamp((tm + uTriOffset) * (1.0 + uTriScale.xyz) - 0.5 * uTriScale.xyz, 0.0, 1.0)
              * vec3(uTriCol[0].w, uTriCol[1].w, uTriCol[2].w);
            float tr = mix(uPbrA.z, uPbrA.w, effMask.g);
            float tmet = effMask.r;
            for (int i = 2; i >= 0; --i) {
              float wi = tw[i];
              albedo = mix(albedo, uTriCol[i].rgb, wi);
              tr = mix(tr, uTriRough[i], wi);
              tmet = mix(tmet, uTriMetal[i], wi);
            }
            effMask.rg = vec2(tmet, tr);
            gRoughDirect = 1.0;
          }
          if (uInt[0].x > 0.5 && uShading > 1.5) {
            float ia = mix(texel.a, nmTex.a, uInt[0].z) * uInt[0].w;
            albedo = mix(albedo * interiorRoom(geomN, n, v), albedo, clamp(ia, 0.0, 1.0));
          }
          if (uFv[0].x > 0.5 && uShading > 1.5) {
            float fa = clamp(mix(texel.a, nmTex.a, uFv[0].w) * uFv[3].w, 0.0, 1.0);
            albedo = min(albedo * fakeVolume(geomN, n, v, fa), vec3(1.0));
          }
          if (uGlint[0].x > 0.5 && uShading > 1.5) {
            albedo = min(albedo + uGlint[2].rgb * fakeGlint(abs(dot(n, v)), layCover), vec3(1.0));
          }
          if (detailWeight > 0.0 && uDetailParams.x < 1.0) {
            vec3 overlay = srgbToLinear(uDetailOverlay.rgb);
            vec3 tinted = mix(clamp(albedo * overlay * uDetailBrightness, 0.0, 1.0), overlay, uDetailOverlay.a);
            albedo = mix(albedo, tinted, detailWeight * (1.0 - uDetailParams.x) * (1.0 - detail.b));
          }
          if (layCover > 1e-3) {
            vec3 layAlb = srgbToLinear(layBase.rgb) * srgbToLinear(uLayerTint.rgb) * uLayerTint.w;
            albedo = mix(albedo, clamp(layAlb, 0.0, 2.0), layCover);
            // Layer bump map packs roughness in B and AO in A (HGRP Lit _Layer1BumpMap)
            float layRough = gRoughDirect > 0.5 ? mix(uPbrA.z, uPbrA.w, layBump.b) : layBump.b;
            effMask.rgb = mix(effMask.rgb, vec3(0.0, layRough, layBump.a), layCover);
          }
          albedoForEmissive = albedo;
          if (uOutline.x > 0.0) {
            vec3 edge = max(vec3(0.0), mix(vec3(luma(albedo)), albedo, uOutline.w)) * uOutline.z;
            if (uOutlineTint.w > 0.5) edge = uOutlineTint.rgb;
            outColor = vec4(uPbrC.y > 0.5 ? edge : toSrgb(acesModified(edge)), 1.0);
            return;
          }
          color = uEffect > 0.5
            ? albedo
            : character
            ? characterShade(albedo, n, specN, v, uv, effMask, texel.a)
            : uShading > 0.5
            ? gameShade(albedo, n, v, effMask, detail, detailWeight * (1.0 - layCover))
            : albedo * (0.48 + key * 0.55 + fill * 0.16) + vec3(0.05) * rim;
        } else {
          vec4 srgbTex = texel * uTint;
          if (uAvatar > 0.5) {
            srgbTex.rgb = mix(mix(uAvatarTint, uAvatarBase, texel.g), uAvatarAdd, texel.b) * texel.r;
          }
          albedoForEmissive = srgbToLinear(srgbTex.rgb);
          color = uEffect > 0.5
            ? srgbTex.rgb
            : srgbTex.rgb * (0.55 + key * 0.4 + fill * 0.12) + vec3(0.08) * rim;
        }
      } else {
        vec3 solid = linearPipe ? srgbToLinear(uColor * uTint.rgb) : uColor * uTint.rgb;
        albedoForEmissive = solid;
        color = uEffect > 0.5
          ? solid
          : solid * (0.24 + key * 0.62 + fill * 0.22) + vec3(linearPipe ? 0.18 : 0.32) * rim + vec3(0.18) * spec;
      }

      vec3 emission = uEmission;
      if (uEmissiveCfg.x > 0.5) {
        float facing = dot(mix(n, geomN, uRimParams.z), v);
        emission = hgrpEmission(albedoForEmissive, texel.a, maskTex, nmTex, vec4(srgbToLinear(emTex.rgb), emTex.a), facing);
      } else if (uHasEmissionTexture > 0.5) {
        emission *= linearPipe ? srgbToLinear(emTex.rgb) : emTex.rgb;
      }
      emission += gSfrEmit;
      if (uLitMatcap > 0.0) emission += srgbToLinear(texture(uMatcap, normalize(n).xy * 0.5 + 0.5).rgb) * uLitMatcap;
      if (uCpx[0].w > 0.5) emission += characterParallax(geomN, v, (uHasTexture > 0.5 ? texel.a : 1.0) * uCpx[0].z);
      if (uPxCfg.x > 0.5) emission += parallaxGlow(geomN, v, uHasTexture > 0.5 ? texel.a : 1.0, nmTex, maskTex);
      if (dot(emission, emission) > 0.0) {
        if (!linearPipe) {
          color = toSrgb(acesModified(srgbToLinear(color) + emission));
        } else {
          color += emission;
        }
      }

      if (linearPipe && uPbrC.y < 0.5) {
        color = toSrgb(acesModified(color));
      }
      if (uPbrC.y > 0.5) {
        // Offscreen HDR target uses Porter-Duff premultiplied linear radiance + foreground coverage.
        // Both additive (uEffect > 0.5, src=ONE dst=ONE) and transparent alpha-over multiply by alpha
        // so additive flares/particles with RGB=white + Alpha=shape never draw solid square cards.
        float outAlpha = uPremultiply < -0.5 ? 1.0 : (uEffect > 0.5 ? 0.0 : alpha);
        vec3 outRgb = uPremultiply < -0.5 ? color : color * alpha;
        outColor = vec4(outRgb, outAlpha);
      } else {
        if (uPremultiply > 0.5 || uEffect > 0.5) color *= alpha;
        outColor = vec4(color, alpha);
      }
    }
  `;

  const MODEL_POST_VS_300 = `#version 300 es
    out vec2 vUv;
    void main() {
      vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
      vUv = p;
      gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
    }
  `;

  const MODEL_BLOOM_FS_300 = `#version 300 es
    precision highp float;
    in vec2 vUv;
    uniform sampler2D uSrc;
    uniform vec2 uTexel;
    uniform int uPass; // 0 = prefilter + 13-tap downsample, 1 = 9-tap tent blur
    out vec4 outColor;
    vec3 prefilter(vec3 c) {
      float br = max(c.r, max(c.g, c.b));
      const float threshold = 0.90;
      const float knee = 0.45;
      float soft = clamp(br - threshold + knee, 0.0, 2.0 * knee);
      soft = (soft * soft) / (4.0 * knee + 1e-4);
      float contrib = max(soft, br - threshold) / max(br, 1e-4);
      return min(c * contrib, vec3(64.0));
    }
    void main() {
      if (uPass == 0) {
        vec3 a = texture(uSrc, vUv + uTexel * vec2(-1.0, -1.0)).rgb;
        vec3 b = texture(uSrc, vUv + uTexel * vec2( 1.0, -1.0)).rgb;
        vec3 c = texture(uSrc, vUv + uTexel * vec2(-1.0,  1.0)).rgb;
        vec3 d = texture(uSrc, vUv + uTexel * vec2( 1.0,  1.0)).rgb;
        vec3 e = texture(uSrc, vUv).rgb;
        vec3 col = prefilter(e) * 0.5 + (prefilter(a) + prefilter(b) + prefilter(c) + prefilter(d)) * 0.125;
        outColor = vec4(col, 1.0);
      } else {
        vec3 s = texture(uSrc, vUv).rgb * 4.0;
        s += texture(uSrc, vUv + vec2( uTexel.x, 0.0)).rgb * 2.0;
        s += texture(uSrc, vUv + vec2(-uTexel.x, 0.0)).rgb * 2.0;
        s += texture(uSrc, vUv + vec2(0.0,  uTexel.y)).rgb * 2.0;
        s += texture(uSrc, vUv + vec2(0.0, -uTexel.y)).rgb * 2.0;
        s += texture(uSrc, vUv + vec2( uTexel.x,  uTexel.y)).rgb;
        s += texture(uSrc, vUv + vec2(-uTexel.x,  uTexel.y)).rgb;
        s += texture(uSrc, vUv + vec2( uTexel.x, -uTexel.y)).rgb;
        s += texture(uSrc, vUv + vec2(-uTexel.x, -uTexel.y)).rgb;
        outColor = vec4(s / 16.0, 1.0);
      }
    }
  `;

  const MODEL_COMPOSITE_FS_300 = `#version 300 es
    precision highp float;
    in vec2 vUv;
    uniform sampler2D uHdr;
    uniform sampler2D uBloom;
    uniform vec3 uBgSrgb;
    out vec4 outColor;
    vec3 srgbToLinear(vec3 c) {
      vec3 x = max(c, vec3(0.0));
      return mix(x / 12.92, pow((x + 0.055) / 1.055, vec3(2.4)), step(vec3(0.04045), x));
    }
    vec3 toSrgb(vec3 c) {
      vec3 x = clamp(c, 0.0, 1.0);
      return mix(x * 12.92, 1.055 * pow(x, vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), x));
    }
    vec3 acesModified(vec3 x) {
      vec3 v = max(x, vec3(0.0));
      const mat3 IN = mat3(
        0.59719, 0.07600, 0.02840,
        0.35458, 0.90834, 0.13383,
        0.04823, 0.01566, 0.83777
      );
      const mat3 OUT = mat3(
         1.60475, -0.10208, -0.00327,
        -0.53108,  1.10813, -0.07276,
        -0.07367, -0.00605,  1.07602
      );
      vec3 a = IN * v;
      vec3 b = (a * (a + 0.0245786) - 0.000090537) / (a * (0.983729 * a + 0.4329510) + 0.238081);
      return clamp(OUT * b, 0.0, 1.0);
    }
    void main() {
      vec4 scene = texture(uHdr, vUv);
      vec3 bloom = texture(uBloom, vUv).rgb * 0.28;
      float cov = clamp(scene.a, 0.0, 1.0);
      if (cov <= 1e-4 && dot(scene.rgb, scene.rgb) <= 1e-7 && dot(bloom, bloom) <= 1e-7) {
        outColor = vec4(uBgSrgb, 1.0);
        return;
      }
      vec3 bgLin = srgbToLinear(uBgSrgb);
      vec3 comp = toSrgb(acesModified(max(scene.rgb + bloom, vec3(0.0))));
      if (cov >= 0.999) {
        outColor = vec4(comp, 1.0);
        return;
      }
      vec3 totalSrgb = toSrgb(acesModified(max(scene.rgb + bgLin * (1.0 - cov) + bloom, vec3(0.0))));
      // Preserve exact theme background hue when only faint bloom touches uncovered pixels
      vec3 faintBg = toSrgb(clamp(bgLin + bloom, 0.0, 1.0));
      float fgPresence = clamp(cov + max(scene.r, max(scene.g, scene.b)), 0.0, 1.0);
      outColor = vec4(mix(faintBg, totalSrgb, fgPresence), 1.0);
    }
  `;

  const MODEL_VERTEX_SHADER = `
    attribute vec3 aPosition;
    attribute vec3 aNormal;
    attribute vec2 aUv;
    attribute vec2 aUv1;
    uniform mat4 uModelView;
    uniform mat4 uProjection;
    varying vec3 vNormal;
    varying vec3 vView;
    varying vec2 vUv;
    varying vec2 vUv1;
    void main() {
      vec4 viewPos = uModelView * vec4(aPosition, 1.0);
      vNormal = mat3(uModelView) * aNormal;
      vView = viewPos.xyz;
      vUv = aUv;
      vUv1 = aUv1;
      gl_Position = uProjection * viewPos;
    }
  `;

  const MODEL_FRAGMENT_SHADER = `
    precision mediump float;
    varying vec3 vNormal;
    varying vec3 vView;
    varying vec2 vUv;
    varying vec2 vUv1;
    uniform vec3 uColor;
    uniform sampler2D uTexture;
    uniform float uHasTexture;
    uniform vec4 uTint;
    uniform float uAvatar;
    uniform vec3 uAvatarBase;
    uniform vec3 uAvatarTint;
    uniform vec3 uAvatarAdd;
    uniform vec3 uEmission;
    uniform sampler2D uEmissionTexture;
    uniform float uHasEmissionTexture;
    uniform float uAlphaClip;
    uniform float uAlphaNro;
    uniform vec2 uCrossCard; // TreeFoliageCardMeshLod cross-card view culling: threshold, fade (fade < 0 = off)
    uniform float uEffect;
    uniform float uPremultiply;
    uniform float uInspection;
    uniform float uChannel;
    uniform vec4 uUvTransform;
    uniform vec2 uMirrorOnce;
    uniform float uShading;
    uniform sampler2D uRampTexture;
    uniform float uHasRamp;
    uniform sampler2D uMaskTexture;
    uniform float uHasMask;
    ${MODEL_HGRP_INPUTS}
    float luma(vec3 c) { return dot(c, vec3(0.299, 0.587, 0.114)); }
    ${MODEL_RAMP_TINT}
    float ggx(float nh, float nv, float rough) {
      float a = max(rough * rough, 1.0 / 128.0);
      float a2 = a * a;
      float d = nh * nh * (a2 - 1.0) + 1.0;
      return clamp(a2 / (d * d) * 0.5 / (nv * 2.0 + a + 1e-4), 0.0, 20.0);
    }
    vec3 gameShade(vec3 albedo, vec3 n, vec3 v, vec4 mask) {
      vec3 l = normalize(vec3(0.45, 0.6, 0.65));
      vec3 h = normalize(l + v);
      float nl = dot(n, l);
      float nv = max(dot(n, v), 1e-3);
      float nh = max(dot(n, h), 0.0);
      if (uShading < 1.5) {
        vec4 ramp = uHasRamp > 0.5
          ? texture2D(uRampTexture, vec2(clamp(nl * 0.5 + 0.5, 0.02, 0.98), 0.5))
          : vec4(1.0, 1.0, 1.0, smoothstep(-0.05, 0.05, nl));
        float lit = min(ramp.a, mask.b);
        float metal = mask.r;
        float y = luma(albedo);
        vec3 shadow = clamp(mix(vec3(y), albedo, 1.25), 0.0, 1.0) * 0.55;
        vec3 diffuse = mix(shadow, albedo * (1.0 - metal * 0.96), lit);
        diffuse = rampTint(diffuse, ramp.rgb);
        vec3 f0 = mix(vec3(0.04 * mask.g), albedo, metal);
        vec3 spec = f0 * ggx(nh, nv, 1.0 - mask.a) * lit * mask.g;
        float rim = smoothstep(0.75, 1.0, 1.0 - nv) * 0.12;
        return diffuse + spec * 0.25 + albedo * rim;
      }
      float metal = mask.r;
      float rough = clamp(mix(uPbrA.z, uPbrA.w, mask.g), 0.045, 1.0);
      float ao = mix(1.0, mask.b, uPbrB.x);
      vec3 f0 = mix(vec3(0.04), albedo, metal);
      vec3 sun = (albedo * (1.0 - metal) * 0.75 + f0 * ggx(nh, nv, rough)) * max(nl, 0.0);
      vec3 ambient = mix(vec3(0.30, 0.29, 0.28), vec3(0.50, 0.53, 0.58), n.y * 0.5 + 0.5) * albedo * ao;
      return sun * vec3(1.0, 0.97, 0.92) + ambient;
    }
    void main() {
      vec3 n = normalize(vNormal);
      if (!gl_FrontFacing) n = -n;
      vec3 v = normalize(-vView);
      float key = max(dot(n, normalize(vec3(0.45, 0.6, 0.65))), 0.0);
      float fill = max(dot(n, normalize(vec3(-0.6, -0.15, 0.4))), 0.0);
      float rim = pow(1.0 - max(dot(n, v), 0.0), 3.0);
      float spec = pow(max(dot(n, normalize(normalize(vec3(0.45, 0.6, 0.65)) + v)), 0.0), 32.0);
      vec3 color;
      float alpha = uTint.a;
      vec3 emission = uEmission;
      if (uHasTexture > 0.5) {
        vec2 uv = mix(vUv, vUv1, uUvSets.x) * uUvTransform.xy + uUvTransform.zw;
        if (uInspection > 0.5) uv = mix(uv, clamp(abs(uv), 0.0, 1.0), uMirrorOnce);
        vec4 texel = texture2D(uTexture, uv);
        if (uInspection > 0.5) {
          vec3 inspected = texel.rgb;
          if (uChannel > 0.5 && uChannel < 1.5) inspected = vec3(texel.r);
          else if (uChannel < 2.5 && uChannel > 1.5) inspected = vec3(texel.g);
          else if (uChannel < 3.5 && uChannel > 2.5) inspected = vec3(texel.b);
          else if (uChannel > 3.5) inspected = vec3(texel.a);
          gl_FragColor = vec4(inspected, 1.0); return;
        }
        vec2 pbrUv = mix(vUv, vUv1, uUvSets.y) * uNormalSt.xy + uNormalSt.zw;
        vec4 mask = uHasMask > 0.5 ? texture2D(uMaskTexture, pbrUv) : vec4(0.0, 0.25, 1.0, 0.4);
        vec4 nmTex = uHasNormal > 0.5 ? texture2D(uNormalTexture, pbrUv) : vec4(0.0);
        if (uEmissiveCfg.x > 0.5) {
          vec2 emUv = mix(vUv, vUv1, uUvSets.z) * uEmissionSt.xy + uEmissionSt.zw;
          vec4 glow = uHasEmissionTexture > 0.5 ? texture2D(uEmissionTexture, emUv) : vec4(0.0);
          emission = hgrpEmission(texel.rgb * uTint.rgb, texel.a, mask, nmTex, glow, dot(n,v));
        }
        if (uShading > 1.5) mask.rgb = sceneryMro(texel.a, mask, nmTex);
        texel *= uTint;
        if (uAvatar > 0.5) {
          texel.rgb = mix(mix(uAvatarTint, uAvatarBase, texel.g), uAvatarAdd, texel.b) * texel.r;
        }
        alpha = uAlphaNro > 0.5 && uHasNormal > 0.5 ? nmTex.a * uTint.a : texel.a;
        if (alpha < uAlphaClip) discard;
        color = uEffect > 0.5
          ? texel.rgb
          : uShading > 0.5 ? gameShade(texel.rgb, n, v, mask)
          : texel.rgb * (0.55 + key * 0.4 + fill * 0.12) + vec3(0.08) * rim;
      } else {
        color = uEffect > 0.5
          ? uColor * uTint.rgb
          : uColor * uTint.rgb * (0.24 + key * 0.62 + fill * 0.22) + vec3(0.32) * rim + vec3(0.18) * spec;
      }
      if (uHasEmissionTexture > 0.5 && uEmissiveCfg.x < 0.5) emission *= texture2D(uEmissionTexture, vUv).rgb;
      color += emission;
      if (uPremultiply > 0.5) color *= alpha;
      gl_FragColor = vec4(color, alpha);
    }
  `;

  function createModelHdrTarget(gl, compile) {
    if (!gl.getExtension("EXT_color_buffer_float")) return null;
    gl.getExtension("OES_texture_float_linear");
    const link = (vs, fs) => {
      const p = gl.createProgram();
      gl.attachShader(p, compile(gl.VERTEX_SHADER, vs));
      gl.attachShader(p, compile(gl.FRAGMENT_SHADER, fs));
      gl.linkProgram(p);
      if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p) || "hdr link failed");
      return p;
    };
    const bloomProg = link(MODEL_POST_VS_300, MODEL_BLOOM_FS_300);
    const compProg = link(MODEL_POST_VS_300, MODEL_COMPOSITE_FS_300);
    const quadVao = gl.createVertexArray();
    const hdr = {
      w: 0, h: 0,
      msaaFbo: null, colorRbo: null, depthRbo: null,
      resolveFbo: null, hdrTex: null,
      bloomFboA: null, bloomTexA: null,
      bloomFboB: null, bloomTexB: null,
      ensure(width, height) {
        if (this.w === width && this.h === height && this.msaaFbo) return true;
        this.w = width; this.h = height;
        const makeTex = (tw, th) => {
          const t = gl.createTexture();
          gl.bindTexture(gl.TEXTURE_2D, t);
          gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA16F, tw, th, 0, gl.RGBA, gl.HALF_FLOAT, null);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
          return t;
        };
        if (this.msaaFbo) {
          gl.deleteFramebuffer(this.msaaFbo); gl.deleteRenderbuffer(this.colorRbo); gl.deleteRenderbuffer(this.depthRbo);
          gl.deleteFramebuffer(this.resolveFbo); gl.deleteTexture(this.hdrTex);
          gl.deleteFramebuffer(this.bloomFboA); gl.deleteTexture(this.bloomTexA);
          gl.deleteFramebuffer(this.bloomFboB); gl.deleteTexture(this.bloomTexB);
        }
        const samples = Math.min(4, gl.getParameter(gl.MAX_SAMPLES) || 1);
        this.msaaFbo = gl.createFramebuffer();
        gl.bindFramebuffer(gl.FRAMEBUFFER, this.msaaFbo);
        this.colorRbo = gl.createRenderbuffer();
        gl.bindRenderbuffer(gl.RENDERBUFFER, this.colorRbo);
        gl.renderbufferStorageMultisample(gl.RENDERBUFFER, samples, gl.RGBA16F, width, height);
        gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.RENDERBUFFER, this.colorRbo);
        this.depthRbo = gl.createRenderbuffer();
        gl.bindRenderbuffer(gl.RENDERBUFFER, this.depthRbo);
        // Stencil carries the character pixel family for overlay shadows.
        gl.renderbufferStorageMultisample(gl.RENDERBUFFER, samples, gl.DEPTH24_STENCIL8, width, height);
        gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_STENCIL_ATTACHMENT, gl.RENDERBUFFER, this.depthRbo);
        const okMsaa = gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;

        this.resolveFbo = gl.createFramebuffer();
        gl.bindFramebuffer(gl.FRAMEBUFFER, this.resolveFbo);
        this.hdrTex = makeTex(width, height);
        gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, this.hdrTex, 0);
        const okRes = gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;

        const bw = Math.max(1, width >> 1), bh = Math.max(1, height >> 1);
        this.bloomFboA = gl.createFramebuffer();
        gl.bindFramebuffer(gl.FRAMEBUFFER, this.bloomFboA);
        this.bloomTexA = makeTex(bw, bh);
        gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, this.bloomTexA, 0);

        this.bloomFboB = gl.createFramebuffer();
        gl.bindFramebuffer(gl.FRAMEBUFFER, this.bloomFboB);
        this.bloomTexB = makeTex(bw, bh);
        gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, this.bloomTexB, 0);
        const okBloom = gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;
        gl.bindFramebuffer(gl.FRAMEBUFFER, null);
        return okMsaa && okRes && okBloom;
      },
      begin(width, height) {
        if (!this.ensure(width, height)) return false;
        gl.bindFramebuffer(gl.FRAMEBUFFER, this.msaaFbo);
        gl.viewport(0, 0, width, height);
        gl.depthMask(true);
        gl.disable(gl.BLEND);
        gl.clearColor(0, 0, 0, 0);
        gl.stencilMask(0xff);
        gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT | gl.STENCIL_BUFFER_BIT);
        return true;
      },
      end(background) {
        const w = this.w, h = this.h, bw = Math.max(1, w >> 1), bh = Math.max(1, h >> 1);
        gl.bindFramebuffer(gl.READ_FRAMEBUFFER, this.msaaFbo);
        gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, this.resolveFbo);
        gl.blitFramebuffer(0, 0, w, h, 0, 0, w, h, gl.COLOR_BUFFER_BIT, gl.NEAREST);

        gl.disable(gl.DEPTH_TEST);
        gl.disable(gl.BLEND);
        gl.bindVertexArray(quadVao);

        gl.useProgram(bloomProg);
        gl.uniform1i(gl.getUniformLocation(bloomProg, "uSrc"), 0);
        gl.bindFramebuffer(gl.FRAMEBUFFER, this.bloomFboA);
        gl.viewport(0, 0, bw, bh);
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, this.hdrTex);
        gl.uniform2f(gl.getUniformLocation(bloomProg, "uTexel"), 1 / w, 1 / h);
        gl.uniform1i(gl.getUniformLocation(bloomProg, "uPass"), 0);
        gl.drawArrays(gl.TRIANGLES, 0, 3);

        for (let i = 0; i < 2; i += 1) {
          gl.bindFramebuffer(gl.FRAMEBUFFER, this.bloomFboB);
          gl.bindTexture(gl.TEXTURE_2D, this.bloomTexA);
          gl.uniform2f(gl.getUniformLocation(bloomProg, "uTexel"), 1.5 / bw, 1.5 / bh);
          gl.uniform1i(gl.getUniformLocation(bloomProg, "uPass"), 1);
          gl.drawArrays(gl.TRIANGLES, 0, 3);

          gl.bindFramebuffer(gl.FRAMEBUFFER, this.bloomFboA);
          gl.bindTexture(gl.TEXTURE_2D, this.bloomTexB);
          gl.uniform2f(gl.getUniformLocation(bloomProg, "uTexel"), 2.5 / bw, 2.5 / bh);
          gl.drawArrays(gl.TRIANGLES, 0, 3);
        }

        gl.bindFramebuffer(gl.FRAMEBUFFER, null);
        gl.viewport(0, 0, w, h);
        gl.useProgram(compProg);
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, this.hdrTex);
        gl.uniform1i(gl.getUniformLocation(compProg, "uHdr"), 0);
        gl.activeTexture(gl.TEXTURE1);
        gl.bindTexture(gl.TEXTURE_2D, this.bloomTexA);
        gl.uniform1i(gl.getUniformLocation(compProg, "uBloom"), 1);
        gl.uniform3f(gl.getUniformLocation(compProg, "uBgSrgb"), background.r / 255, background.g / 255, background.b / 255);
        gl.drawArrays(gl.TRIANGLES, 0, 3);
        gl.bindVertexArray(null);
      },
    };
    return hdr;
  }

  function createModelGl(canvas) {
    const options = { antialias: true, alpha: false, preserveDrawingBuffer: false, stencil: true };
    let gl = canvas.getContext("webgl2", options);
    const isWebGl2 = Boolean(gl);
    if (!gl) gl = canvas.getContext("webgl", options) || canvas.getContext("experimental-webgl", options);
    if (!gl) return null;

    const compile = (type, source) => {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
        throw new Error(gl.getShaderInfoLog(shader) || "shader compile failed");
      }
      return shader;
    };
    try {
      const program = gl.createProgram();
      gl.attachShader(program, compile(gl.VERTEX_SHADER, isWebGl2 ? MODEL_VERTEX_SHADER_300 : MODEL_VERTEX_SHADER));
      gl.attachShader(program, compile(gl.FRAGMENT_SHADER, isWebGl2 ? MODEL_FRAGMENT_SHADER_300 : MODEL_FRAGMENT_SHADER));
      gl.linkProgram(program);
      if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
        throw new Error(gl.getProgramInfoLog(program) || "program link failed");
      }
      let hdr = null;
      if (isWebGl2) {
        try { hdr = createModelHdrTarget(gl, compile); } catch (_) { hdr = null; }
      }
      return {
        context: gl,
        program,
        isWebGl2,
        hdr,
        uint32Indices: isWebGl2 || Boolean(gl.getExtension("OES_element_index_uint")),
        aPosition: gl.getAttribLocation(program, "aPosition"),
        aNormal: gl.getAttribLocation(program, "aNormal"),
        aUv: gl.getAttribLocation(program, "aUv"),
        aUv1: gl.getAttribLocation(program, "aUv1"),
        aTangent: gl.getAttribLocation(program, "aTangent"),
        uUvSets: gl.getUniformLocation(program, "uUvSets"),
        uRimColor: gl.getUniformLocation(program, "uRimColor"),
        uRimParams: gl.getUniformLocation(program, "uRimParams"),
        uScatter: gl.getUniformLocation(program, "uScatter"),
        uModelView: gl.getUniformLocation(program, "uModelView"),
        uProjection: gl.getUniformLocation(program, "uProjection"),
        uColor: gl.getUniformLocation(program, "uColor"),
        uTexture: gl.getUniformLocation(program, "uTexture"),
        uHasTexture: gl.getUniformLocation(program, "uHasTexture"),
        uTint: gl.getUniformLocation(program, "uTint"),
        uAvatar: gl.getUniformLocation(program, "uAvatar"),
        uAvatarBase: gl.getUniformLocation(program, "uAvatarBase"),
        uAvatarTint: gl.getUniformLocation(program, "uAvatarTint"),
        uAvatarAdd: gl.getUniformLocation(program, "uAvatarAdd"),
        uEmission: gl.getUniformLocation(program, "uEmission"),
        uEmissionTexture: gl.getUniformLocation(program, "uEmissionTexture"),
        uHasEmissionTexture: gl.getUniformLocation(program, "uHasEmissionTexture"),
        uEmissiveCfg: gl.getUniformLocation(program, "uEmissiveCfg"),
        uEmissionGBA: gl.getUniformLocation(program, "uEmissionGBA"),
        uAlphaClip: gl.getUniformLocation(program, "uAlphaClip"),
        uAlphaNro: gl.getUniformLocation(program, "uAlphaNro"),
        uCrossCard: gl.getUniformLocation(program, "uCrossCard"),
        uEffect: gl.getUniformLocation(program, "uEffect"),
        uPremultiply: gl.getUniformLocation(program, "uPremultiply"),
        uInspection: gl.getUniformLocation(program, "uInspection"),
        uChannel: gl.getUniformLocation(program, "uChannel"),
        uUvTransform: gl.getUniformLocation(program, "uUvTransform"),
        uNormalSt: gl.getUniformLocation(program, "uNormalSt"),
        uEmissionSt: gl.getUniformLocation(program, "uEmissionSt"),
        uDetailTexture: gl.getUniformLocation(program, "uDetailTexture"),
        px: isWebGl2 ? Object.fromEntries(["A", "B", "Cfg", "Color", "Dark"]
          .map(name => [name, gl.getUniformLocation(program, "uPx" + name)])) : null,
        uDetailSt: gl.getUniformLocation(program, "uDetailSt"),
        uDetailParams: gl.getUniformLocation(program, "uDetailParams"),
        macro: isWebGl2 ? gl.getUniformLocation(program, "uMacro") : null,
        interior: isWebGl2 ? gl.getUniformLocation(program, "uInt") : null,
        fakeVolume: isWebGl2 ? gl.getUniformLocation(program, "uFv") : null,
        litMatcap: isWebGl2 ? gl.getUniformLocation(program, "uLitMatcap") : null,
        glint: isWebGl2 ? gl.getUniformLocation(program, "uGlint") : null,
        pup: isWebGl2 ? gl.getUniformLocation(program, "uPup") : null,
        matEnv: isWebGl2 ? gl.getUniformLocation(program, "uMatEnv") : null,
        cpx: isWebGl2 ? gl.getUniformLocation(program, "uCpx") : null,
        uv2c: isWebGl2 ? gl.getUniformLocation(program, "uUv2c") : null,
        fur: isWebGl2 ? gl.getUniformLocation(program, "uFur") : null,
        voff: isWebGl2 ? gl.getUniformLocation(program, "uVoff") : null,
        uVoffTex: isWebGl2 ? gl.getUniformLocation(program, "uVoffTex") : null,
        uVoffMask: isWebGl2 ? gl.getUniformLocation(program, "uVoffMask") : null,
        coat: isWebGl2 ? gl.getUniformLocation(program, "uCoat") : null,
        silk: isWebGl2 ? gl.getUniformLocation(program, "uSilk") : null,
        uNprSpec: isWebGl2 ? gl.getUniformLocation(program, "uNprSpec") : null,
        sfr: isWebGl2 ? gl.getUniformLocation(program, "uSfr") : null,
        vfxs: isWebGl2 ? gl.getUniformLocation(program, "uVfx") : null,
        tri: isWebGl2 ? Object.fromEntries(["Cfg", "St", "Scale", "Offset", "Col", "Rough", "Metal"]
          .map(name => [name, gl.getUniformLocation(program, "uTri" + name)])) : null,
        uDetailOverlay: gl.getUniformLocation(program, "uDetailOverlay"),
        uDetailBrightness: gl.getUniformLocation(program, "uDetailBrightness"),
        uMirrorOnce: gl.getUniformLocation(program, "uMirrorOnce"),
        uShading: gl.getUniformLocation(program, "uShading"),
        uRampTexture: gl.getUniformLocation(program, "uRampTexture"),
        uHasRamp: gl.getUniformLocation(program, "uHasRamp"),
        character: isWebGl2 ? Object.fromEntries([
          "NprShadow", "SplitScale", "HairShader", "SpecMode", "SpecRamp", "HasSkinLut", "SkinLut",
          "HasFace", "FaceSdf", "FaceMask", "FaceRim", "FaceScales", "HasHighlight",
          "Highlight", "HighlightShift", "Strands", "StrandParams", "Secondary",
          "Stroke", "StrokeSt", "StrokeScale", "Matcap", "MatcapColor", "MatcapScale", "Aniso", "AnisoColor",
          "EyeTint", "EyeGlint", "EyeScatter", "HairLine",
          "Outline", "OutlineTint", "OutlineMask", "UseOutlineMask", "Viewport", "OutlineFx", "FlatColor",
        ].map(name => [name, gl.getUniformLocation(program, "u" + name)])) : null,
        uMaskTexture: gl.getUniformLocation(program, "uMaskTexture"),
        uHasMask: gl.getUniformLocation(program, "uHasMask"),
        uNormalTexture: gl.getUniformLocation(program, "uNormalTexture"),
        uHasNormal: gl.getUniformLocation(program, "uHasNormal"),
        uPbrA: gl.getUniformLocation(program, "uPbrA"),
        uPbrB: gl.getUniformLocation(program, "uPbrB"),
        uPbrC: gl.getUniformLocation(program, "uPbrC"),
        uLayerBaseTex: isWebGl2 ? gl.getUniformLocation(program, "uLayerBaseTex") : null,
        uLayerBumpTex: isWebGl2 ? gl.getUniformLocation(program, "uLayerBumpTex") : null,
        uLayerMaskTex: isWebGl2 ? gl.getUniformLocation(program, "uLayerMaskTex") : null,
        uLayerCfg: isWebGl2 ? gl.getUniformLocation(program, "uLayerCfg") : null,
        uLayerSt: isWebGl2 ? gl.getUniformLocation(program, "uLayerSt") : null,
        uLayerTop: isWebGl2 ? gl.getUniformLocation(program, "uLayerTop") : null,
        uLayerTint: isWebGl2 ? gl.getUniformLocation(program, "uLayerTint") : null,
        uVfxCfg: isWebGl2 ? gl.getUniformLocation(program, "uVfxCfg") : null,
        uV2A: isWebGl2 ? gl.getUniformLocation(program, "uV2A") : null,
        uV2Tint: isWebGl2 ? gl.getUniformLocation(program, "uV2Tint") : null,
        uV2Opt: isWebGl2 ? gl.getUniformLocation(program, "uV2Opt") : null,
        uV2BlendTint: isWebGl2 ? gl.getUniformLocation(program, "uV2BlendTint") : null,
        uV2Dist: isWebGl2 ? gl.getUniformLocation(program, "uV2Dist") : null,
        uV2DistI: isWebGl2 ? gl.getUniformLocation(program, "uV2DistI") : null,
        uV2Fres: isWebGl2 ? gl.getUniformLocation(program, "uV2Fres") : null,
        uV2FresColor: isWebGl2 ? gl.getUniformLocation(program, "uV2FresColor") : null,
        uEroP: isWebGl2 ? gl.getUniformLocation(program, "uEroP") : null,
        uEroC: isWebGl2 ? gl.getUniformLocation(program, "uEroC") : null,
        uV2Out: isWebGl2 ? gl.getUniformLocation(program, "uV2Out") : null,
        uV2Uv: isWebGl2 ? gl.getUniformLocation(program, "uV2Uv") : null,
        uV2SC: isWebGl2 ? gl.getUniformLocation(program, "uV2SC") : null,
        uVlb: isWebGl2 ? gl.getUniformLocation(program, "uVlb") : null,
        uFvf: isWebGl2 ? gl.getUniformLocation(program, "uFvf") : null,
        uFogBox: isWebGl2 ? gl.getUniformLocation(program, "uFogBox") : null,
        uV2SK: isWebGl2 ? gl.getUniformLocation(program, "uV2SK") : null,
        uV2SD: isWebGl2 ? gl.getUniformLocation(program, "uV2SD") : null,
        uV2SW: isWebGl2 ? gl.getUniformLocation(program, "uV2SW") : null,
        uV2SDis: isWebGl2 ? gl.getUniformLocation(program, "uV2SDis") : null,
        uV2Nrm: isWebGl2 ? gl.getUniformLocation(program, "uV2Nrm") : null,
        uV2Lit: isWebGl2 ? gl.getUniformLocation(program, "uV2Lit") : null,
        uV2Screen: isWebGl2 ? gl.getUniformLocation(program, "uV2Screen") : null,
        uV2Hg: isWebGl2 ? gl.getUniformLocation(program, "uV2Hg") : null,
        uV2Emis: isWebGl2 ? gl.getUniformLocation(program, "uV2Emis") : null,
        uV2EmisSt: isWebGl2 ? gl.getUniformLocation(program, "uV2EmisSt") : null,
        uV2Dec: isWebGl2 ? gl.getUniformLocation(program, "uV2Dec") : null,
        uV2DecC: isWebGl2 ? gl.getUniformLocation(program, "uV2DecC") : null,
        uV2DecN: isWebGl2 ? gl.getUniformLocation(program, "uV2DecN") : null,
        uV2Viewport: isWebGl2 ? gl.getUniformLocation(program, "uV2Viewport") : null,
        uOverlay: isWebGl2 ? gl.getUniformLocation(program, "uOverlay") : null,
        textures: new Map(),
        uploaded: null,
        buffers: null,
        lost: false,
      };
    } catch (error) {
      console.warn("[assets] WebGL model viewer unavailable:", error);
      return null;
    }
  }

  // Material name -> base-colour texture rel, from the index's Material
  // relations. FBX materials carry only their Unity name, so a name whose
  // exported materials disagree on the base map stays untextured.
  const MODEL_BASE_TEXTURE_SLOTS = ["_BaseMap", "_BaseColorMap", "_MainTex"];

  // The texture a material's colour comes from. Dyed CharacterNPR fur
  // (blend.furDye, black _BaseColor) takes its colour from _FurDyeMap.
  function materialBaseTextureRel(relation) {
    const textures = relation?.textures || [];
    const slot = (key) => textures.find((texture) => texture.slot === key && texture.rel)?.rel || "";
    if (relation?.blend?.furDye > 0 && slot("_FurDyeMap")) return slot("_FurDyeMap");
    return MODEL_BASE_TEXTURE_SLOTS.map(slot).find(Boolean) || "";
  }
  function materialBaseTextureIndex(source = ASSET_STATE) {
    if (source.materialBaseTextures?.source === source.relations) return source.materialBaseTextures.byName;
    const candidates = new Map();
    for (const [rel, relation] of Object.entries(source.relations || {})) {
      const match = rel.match(/^Unity\/Material\/(.+)_p[0-9A-F]{16}\.json$/i);
      if (!match) continue;
      const name = match[1].toLowerCase();
      if (!candidates.has(name)) candidates.set(name, new Set());
      candidates.get(name).add(materialBaseTextureRel(relation));
    }
    // When same-name materials disagree, keep the one texture named after
    // the material itself (M_x -> T_x...); otherwise leave it untextured.
    const byName = new Map();
    for (const [name, rels] of candidates) {
      if (rels.size === 1) {
        byName.set(name, [...rels][0]);
        continue;
      }
      const stem = name.replace(/^m_/, "");
      const own = [...rels].filter((rel) => rel && rel.split("/").pop().toLowerCase().replace(/^t_/, "").startsWith(stem));
      byName.set(name, own.length === 1 ? own[0] : "");
    }
    source.materialBaseTextures = { source: source.relations, byName };
    return byName;
  }

  // How a material blends (index `blend`: render queue, Unity BlendMode
  // src/dst, depth write, alpha-test threshold, cull, tint, avatar masks and
  // emission), by material name.
  // Same-name materials take the one whose base texture the viewer chose.
  // Published Material rels by unsigned 16-hex PathID (null when two share
  // one), for the exporter's exact HGMaterialSlots identities.
  function materialRelByPathId(source = ASSET_STATE) {
    if (source.materialPathIds?.source === source.relations) return source.materialPathIds.byId;
    const byId = new Map();
    for (const rel of Object.keys(source.relations || {})) {
      const hex = rel.match(/^Unity\/Material\/.+_p([0-9A-F]{16})\.json$/i)?.[1]?.toUpperCase();
      if (hex) byId.set(hex, byId.has(hex) ? null : rel);
    }
    source.materialPathIds = { source: source.relations, byId };
    return byId;
  }

  function materialBlendIndex(source = ASSET_STATE) {
    if (source.materialBlends?.source === source.relations) return source.materialBlends.byName;
    const chosen = materialBaseTextureIndex(source);
    const byName = new Map();
    for (const [rel, relation] of Object.entries(source.relations || {})) {
      if (!relation?.blend) continue;
      const match = rel.match(/^Unity\/Material\/(.+)_p[0-9A-F]{16}\.json$/i);
      if (!match) continue;
      const name = match[1].toLowerCase();
      if (!byName.has(name) || materialBaseTextureRel(relation) === chosen.get(name)) byName.set(name, relation.blend);
    }
    source.materialBlends = { source: source.relations, byName };
    return byName;
  }

  // Game-shading inputs per material name: the NPR ramp (_DiffRampMap) and
  // mask (_MetallicGlossMap), or the HGRP MRO map (_MROMap). They come from
  // the same name-linked Material as the base texture, so they share its
  // candidate grade; same-name materials take the one whose base was chosen.
  const MATERIAL_SHADING_ENTRIES = new WeakMap();
  const WHITE_RAMP = "white:";
  function materialShadingEntry(relation) {
    if (!relation) return null;
    if (MATERIAL_SHADING_ENTRIES.has(relation)) return MATERIAL_SHADING_ENTRIES.get(relation);
    const entry = computeMaterialShadingEntry(relation);
    MATERIAL_SHADING_ENTRIES.set(relation, entry);
    return entry;
  }
  function computeMaterialShadingEntry(relation) {
    const textures = relation?.textures || [];
    const slot = (key) => textures.find((texture) => texture.slot === key && texture.rel)?.rel || "";
    // _DIFF_RAMP_ON with an empty _DiffRampMap samples the shader's declared
    // default, Unity's "white" texture (e.g. Ardelia's summoned sheep).
    const ramp = slot("_DiffRampMap") || (relation?.blend?.npr ? WHITE_RAMP : "");
    const mg = slot("_MetallicGlossMap");
    const npr = Boolean(ramp || mg || slot("_SDFLightmap") || slot("_ShadowLutTex") || relation?.blend?.avatar);
    // Packed layouts can still reference a dummy _MROMap. Never wait
    // for that texture or let it override the authored normal channels.
    const mro = relation?.blend?.pbr?.cnt > 0 ? "" : slot("_MROMap");
    const cfg = ramp && relation?.blend?.npr;
    const split = cfg?.split != null && slot("_SplitNormalMap");
    const normal = split || (cfg?.normal === false ? "" : slot("_NormalMap") || slot("_BumpMap"));
    const entry = npr
      ? { mode: 1, ramp, mask: cfg ? (cfg.mask === false ? "" : mg) : relation?.blend?.pbr?.mg === 0 ? "" : mg, normal }
      : mro || normal || slot("_BaseColorMap") || relation?.blend?.pbr
      ? { mode: 2, ramp: "", mask: mro, normal }
      : null;
    if (!entry) return null;
    if (cfg) {
      const face = cfg.face && slot("_SDFLightmap") && slot("_SDFMask");
      entry.character = {
        cfg, split: Boolean(split),
        spec: cfg.specRamp != null && slot("_SpecRampMap"),
        lut: cfg.lut && slot("_ShadowLutTex"),
        sdf: face && slot("_SDFLightmap"), faceMask: face,
        highlight: face && cfg.highlight && slot("_HighlightMap"),
        stroke: split && cfg.stroke && slot("_StrokeMap"),
        matcap: cfg.eye && slot("_MatcapTex"),
        lineMap: cfg.line && slot("_LineMap"),
        outlineMask: cfg.outlineMask && slot("_OutlineMask"),
      };
    }
    return entry;
  }
  function materialShadingIndex(source = ASSET_STATE) {
    if (source.materialShading?.source === source.relations) return source.materialShading.byName;
    const chosen = materialBaseTextureIndex(source);
    const byName = new Map();
    for (const [rel, relation] of Object.entries(source.relations || {})) {
      const match = rel.match(/^Unity\/Material\/(.+)_p[0-9A-F]{16}\.json$/i);
      if (!match) continue;
      const entry = computeMaterialShadingEntry(relation);
      if (!entry) continue;
      const name = match[1].toLowerCase();
      if (!byName.has(name) || materialBaseTextureRel(relation) === chosen.get(name)) byName.set(name, entry);
    }
    source.materialShading = { source: source.relations, byName };
    return byName;
  }

  function isVfxRedAlphaTexture(rel) {
    if (!rel) return false;
    return /(?:^|[_/])t_fx_.*_m_p[0-9a-f]{16}\.png$/i.test(rel)
      || /(?:^|[_/])t_fx_(?:mask|flow|noise|smoke)_.*_p[0-9a-f]{16}\.png$/i.test(rel) && !/_(?:d|sub|ui)_p[0-9a-f]{16}\.png$/i.test(rel);
  }

  const VFX_MAT_NAME_RE = /(?:^|_)(?:v?fx|fxmap|fxfac|light|glow|beam|laser|halo|flare|spark|smoke|fire|flame|particle|trail|aura|hologram)(?:_|\d|$)/i;

  // Unity's built-in "white" texture, the declared default of unbound VFX samplers.
  function modelWhiteTexture(state, gl) {
    if (state.whiteTexture) return state.whiteTexture;
    const texture = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([255, 255, 255, 255]));
    state.whiteTexture = texture;
    return texture;
  }

  // A stylized fresnel noise map sampled on uv1 needs the mesh's second UV set.
  function sfUsesUv1(sf) {
    return Boolean(sf?.noise && sf.p[8] > 0.5);
  }

  // Unity's built-in "black" texture (e.g. an unbound _PuppetPatternMap).
  function modelBlackTexture(state, gl) {
    if (state.blackTexture) return state.blackTexture;
    const texture = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, texture);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array([0, 0, 0, 0]));
    state.blackTexture = texture;
    return texture;
  }

  // A transparent material's VFX sampling hints, or null when it is not VFX.
  function materialVfxEntry(name, relation) {
    const blend = relation?.blend;
    if (!blend || blend.src === undefined) return null;
    const textures = relation.textures || [];
    const slot = (key) => textures.find((texture) => texture.slot === key && texture.rel)?.rel || "";
    const base = MODEL_BASE_TEXTURE_SLOTS.map((key) => slot(key)).find(Boolean) || "";
    const maskRel = slot("_MaskTex") || slot("_AlphaMask") || slot("_MaskMap") || "";
    const isAdditive = blend.dst === 1;
    const isPremulVfx = blend.src === 1 && blend.dst === 10;
    const isVfx = isAdditive || isPremulVfx || Boolean(maskRel) || VFX_MAT_NAME_RE.test(name);
    if (!isVfx) return null;
    return {
      mainRedAlpha: isVfxRedAlphaTexture(base) ? 1 : 0,
      maskRel,
      maskRedAlpha: isVfxRedAlphaTexture(maskRel) ? 1 : 0,
      maskClamp: maskRel && /_[cC](?:_|\.)/.test(maskRel) ? 1 : 0,
    };
  }
  function materialVfxIndex(source = ASSET_STATE) {
    if (source.materialVfx?.source === source.relations) return source.materialVfx.byName;
    const chosen = materialBaseTextureIndex(source);
    const byName = new Map();
    for (const [rel, relation] of Object.entries(source.relations || {})) {
      const match = rel.match(/^Unity\/Material\/(.+)_p[0-9A-F]{16}\.json$/i);
      if (!match) continue;
      const name = match[1].toLowerCase();
      const entry = materialVfxEntry(name, relation);
      if (!entry) continue;
      if (!byName.has(name) || materialBaseTextureRel(relation) === chosen.get(name)) byName.set(name, entry);
    }
    source.materialVfx = { source: source.relations, byName };
    return byName;
  }

  // Unity BlendMode enum → WebGL factor.
  function modelBlendFactor(gl, mode) {
    return [gl.ZERO, gl.ONE, gl.DST_COLOR, gl.SRC_COLOR, gl.ONE_MINUS_DST_COLOR, gl.SRC_ALPHA,
      gl.ONE_MINUS_SRC_COLOR, gl.DST_ALPHA, gl.ONE_MINUS_DST_ALPHA, gl.SRC_ALPHA_SATURATE,
      gl.ONE_MINUS_SRC_ALPHA][mode] ?? gl.ONE;
  }

  async function modelSha256(bytes) {
    const digest = await crypto.subtle.digest("SHA-256", bytes);
    return Array.from(new Uint8Array(digest), n => n.toString(16).padStart(2, "0")).join("");
  }

  async function previousModelTexture(source, rel) {
    const expected = source.textures[rel];
    if (!expected) return null;
    // The previous export can be pruned. Only byte-identical current
    // copies may stand in for a missing historical texture.
    for (const href of source.textureUrls(rel)) {
      try {
        const response = await fetch(href, { signal: source.signal });
        if (!response.ok) continue;
        const blob = await response.blob();
        if (await modelSha256(await blob.arrayBuffer()) === expected) return blob;
      } catch (error) {
        if (source.signal.aborted) return null;
      }
    }
    return null;
  }

  function modelGroupTexture(state, material, textureRel = null) {
    const source = state.materialSource || ASSET_STATE;
    const rel = textureRel ?? (material ? materialBaseTextureIndex(source).get(material.toLowerCase()) : "");
    if (!rel) return null;
    const previous = source !== ASSET_STATE;
    const key = previous ? "previous:" + rel : rel;
    let entry = state.textures.get(key);
    if (!entry) {
      const gl = state.context;
      entry = { texture: null };
      state.textures.set(key, entry);
      const image = new Image();
      image.onload = () => {
        if (previous) URL.revokeObjectURL(image.src);
        if (state.lost) return;
        const texture = gl.createTexture();
        gl.bindTexture(gl.TEXTURE_2D, texture);
        gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
        gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
        const powerOfTwo = (n) => (n & (n - 1)) === 0;
        // Retail Texture2D sampler (m_TextureSettings): [wrapU, wrapV, filter],
        // published only when it is not Repeat + bilinear/trilinear.
        // Unity wrap 0 Repeat, 1 Clamp, 2 Mirror, 3 MirrorOnce (no WebGL
        // equivalent; mirrored repeat agrees inside [-1, 1]); filter 0 Point.
        const sampler = source.relations?.[rel]?.sampler || [0, 0, 1];
        const wraps = [gl.REPEAT, gl.CLAMP_TO_EDGE, gl.MIRRORED_REPEAT, gl.MIRRORED_REPEAT];
        const point = sampler[2] === 0;
        // WebGL1 can only repeat and mipmap power-of-two textures.
        if (state.isWebGl2 || (powerOfTwo(image.width) && powerOfTwo(image.height))) {
          gl.generateMipmap(gl.TEXTURE_2D);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, point ? gl.NEAREST_MIPMAP_NEAREST : gl.LINEAR_MIPMAP_LINEAR);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, wraps[sampler[0]] ?? gl.REPEAT);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, wraps[sampler[1]] ?? gl.REPEAT);
        } else {
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, point ? gl.NEAREST : gl.LINEAR);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
        }
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, point ? gl.NEAREST : gl.LINEAR);
        entry.texture = texture;
        state.redraw();
      };
      image.onerror = () => {
        if (previous) {
          URL.revokeObjectURL(image.src);
          if (!source.signal.aborted) source.onMissing?.();
        }
        console.warn("[assets] model texture failed to load:", rel);
      };
      if (previous) {
        previousModelTexture(source, rel).then(blob => {
          if (state.lost || source.signal.aborted) return;
          if (blob) image.src = URL.createObjectURL(blob);
          else source.onMissing?.();
        });
      } else {
        image.src = assetHref(rel);
      }
    }
    return entry.texture;
  }

  function uploadModelGl(state, model) {
    const gl = state.context;
    if (state.buffers) {
      for (const name of ["position", "normal", "tangent", "uv", "uv1", "index", "sortedIndex"]) {
        if (state.buffers[name]) gl.deleteBuffer(state.buffers[name]);
      }
    }

    // Without 32-bit index support, large meshes are drawn unindexed. The
    // expansion keeps index order, so material groups keep their ranges.
    const needsUnindexed = !state.uint32Indices && model.vertexCount > 65535;
    const uploadAttribute = (values, width) => {
      if (!values) return null;
      if (needsUnindexed) {
        const expanded = new Float32Array(model.indices.length * width);
        for (let i = 0; i < model.indices.length; i++) {
          const src = model.indices[i] * width;
          for (let j = 0; j < width; j++) expanded[i * width + j] = values[src + j];
        }
        values = expanded;
      }
      const buffer = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.bufferData(gl.ARRAY_BUFFER, values, gl.STATIC_DRAW);
      return buffer;
    };
    const indices = needsUnindexed ? null : state.uint32Indices ? model.indices : Uint16Array.from(model.indices);
    let index = null;
    if (indices) {
      index = gl.createBuffer();
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, index);
      gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, indices, gl.STATIC_DRAW);
    }
    const count = model.indices.length;
    state.buffers = {
      position: uploadAttribute(model.positions, 3),
      normal: uploadAttribute(model.normals, 3),
      tangent: state.aTangent >= 0 ? uploadAttribute(model.tangents, 3) : null,
      uv: uploadAttribute(model.uvs, 2),
      uv1: uploadAttribute(model.uvs1, 2),
      index,
      sortedIndex: null,
      indexType: indices instanceof Uint16Array ? gl.UNSIGNED_SHORT : gl.UNSIGNED_INT,
      indexSize: indices instanceof Uint16Array ? 2 : 4,
      count,
      groups: model.groups?.length ? model.groups : [{ material: "", start: 0, count }],
      unindexed: needsUnindexed,
    };
    state.uploaded = model;
    state.uploadedPose = model.poseVersion || 0;
  }

  // Animation playback rewrites positions, normals and tangents in place;
  // refresh those buffers without rebuilding the index or UV streams.
  function refreshModelPoseGl(state, model) {
    const gl = state.context, buffers = state.buffers;
    const refresh = (buffer, values, width) => {
      if (!buffer || !values) return;
      if (buffers.unindexed) {
        const expanded = new Float32Array(model.indices.length * width);
        for (let i = 0; i < model.indices.length; i++) {
          const src = model.indices[i] * width;
          for (let j = 0; j < width; j++) expanded[i * width + j] = values[src + j];
        }
        values = expanded;
      }
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, values);
    };
    refresh(buffers.position, model.positions, 3);
    refresh(buffers.normal, model.normals, 3);
    refresh(buffers.tangent, model.tangents, 3);
    state.uploadedPose = model.poseVersion || 0;
  }

  // WebGL2 guarantees 16 fragment texture units. Units 0–8 belong to the
  // shared base, emission, ramp, packed maps and HGRP surface layers.
  function bindCharacterLighting(state, character) {
    const gl = state.context, u = state.character;
    const cfg = character?.cfg;
    const bind = (uniform, unit, rel) => {
      if (!rel) return false;
      const map = modelGroupTexture(state, "", rel);
      if (!map) return false;
      gl.activeTexture(gl.TEXTURE0 + unit);
      gl.bindTexture(gl.TEXTURE_2D, map);
      gl.uniform1i(uniform, unit);
      return true;
    };
    gl.uniform3f(u.NprShadow, ...(cfg?.shadow || [0.55, 1]), cfg?.specular ?? 0);
    gl.uniform1f(u.SplitScale, character?.split ? cfg.split : -1);
    gl.uniform1f(u.HairShader, cfg?.hair ? 1 : 0);
    gl.uniform1f(u.SpecMode, bind(u.SpecRamp, 9, character?.spec) ? cfg.specRamp : -1);
    gl.uniform1i(u.HasSkinLut, bind(u.SkinLut, 10, character?.lut));
    const sdf = bind(u.FaceSdf, 11, character?.sdf);
    const mask = bind(u.FaceMask, 12, character?.faceMask);
    gl.uniform1i(u.HasFace, sdf && mask);
    if (sdf && mask) {
      const [r, g, b, low, high] = cfg.face;
      gl.uniform3f(u.FaceRim, r, g, b);
      gl.uniform2f(u.FaceScales, low, high);
    }
    const highlight = bind(u.Highlight, 13, character?.highlight);
    gl.uniform1i(u.HasHighlight, sdf && mask && highlight);
    if (highlight) gl.uniform2f(u.HighlightShift, ...cfg.highlight);
    if (character?.split && cfg.strands) {
      const [first, second, width, fade, dir, intensity, weight] = cfg.strands;
      gl.uniform4f(u.Strands, first, second, width, fade);
      gl.uniform3f(u.StrandParams, dir, intensity, weight);
      gl.uniform3f(u.Secondary, ...cfg.secondary);
    } else gl.uniform3f(u.StrandParams, 0, 0, 0);
    if (u.HairLine) {
      const ln = cfg?.line;
      const lineMap = ln && !mask && ln[0] > 0.5 ? bind(u.FaceMask, 12, character?.lineMap) : false;
      gl.uniform4fv(u.HairLine, ln
        ? [ln[0], ln[1], ln[2], ln[3], ln[4], ln[5], lineMap ? 1 : 0, 1, ...(ln.slice(6, 10))]
        : new Array(12).fill(0));
    }
    const stroke = bind(u.Stroke, 14, character?.stroke);
    gl.uniform1f(u.StrokeScale, stroke ? cfg.stroke[0] : 0);
    if (stroke) gl.uniform4f(u.StrokeSt, ...cfg.stroke.slice(1));
    if (u.Aniso) {
      const an = cfg?.aniso;
      gl.uniform4fv(u.Aniso, an ? [1, an[0], an[1], an[2], an[3], an[4], 0, 0] : new Array(8).fill(0));
      if (an) gl.uniform3f(u.AnisoColor, ...cfg.anisoColor);
    }
    const eye = bind(u.Matcap, 15, character?.matcap);
    gl.uniform1f(u.MatcapScale, eye ? cfg.matcap[4] : -1);
    if (eye) {
      gl.uniform4f(u.MatcapColor, ...cfg.matcap.slice(0, 4));
      gl.uniform3f(u.EyeTint, ...cfg.eye);
      gl.uniform3f(u.EyeGlint, ...(cfg.glint || [1, 1, 1]));
      gl.uniform3f(u.EyeScatter, ...(cfg.scatter || [1, 1, 1]));
    }
  }

  function renderModelGl(state, model, { width, height }, camera = ASSET_STATE.viewer, options = ASSET_STATE) {
    const gl = state.context;
    if (state.uploaded !== model) uploadModelGl(state, model);
    else if (model.poseVersion && model.poseVersion !== state.uploadedPose) refreshModelPoseGl(state, model);
    const buffers = state.buffers;
    const background = previewBackgroundRgb();
    const modelOnly = options.modelOnly;
    const blends = modelOnly ? null : materialBlendIndex(state.materialSource);
    const vfxIndex = modelOnly ? null : materialVfxIndex(state.materialSource);
    const visible = buffers.groups
      .filter((group) => !modelGroupHidden(model, group))
      .map((group) => ({ group, blend: modelOnly ? null
        : group.blend ?? (group.exactMaterial ? null : blends.get(String(group.material || "").toLowerCase())) ?? null }));

    const useHdr = Boolean(
      state.hdr &&
      options.modelEmission &&
      !modelOnly &&
      !visible.some((item) => item.group.inspection) &&
      state.hdr.begin(gl.drawingBufferWidth, gl.drawingBufferHeight)
    );
    if (!useHdr) {
      if (state.hdr) gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      gl.viewport(0, 0, gl.drawingBufferWidth, gl.drawingBufferHeight);
      gl.clearColor(background.r / 255, background.g / 255, background.b / 255, 1);
      // Reset before clearing, since depthMask also controls depth-buffer clears.
      // Opaque and alpha-tested surfaces must occlude their rear triangles.
      gl.depthMask(true);
      gl.disable(gl.BLEND);
      gl.stencilMask(0xff);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT | gl.STENCIL_BUFFER_BIT);
    }
    gl.enable(gl.DEPTH_TEST);
    // HGRP draws with ZTest LEqual: coplanar effect and overlay shells over
    // the same skinned surface must pass where the base mesh wrote depth.
    gl.depthFunc(gl.LEQUAL);
    // Character pixel family in the stencil (HGRP ReadMask 20 semantics):
    // skin/cloth 4, eye/iris/brow 20, hair 4|8. Overlay shadows test it.
    gl.enable(gl.STENCIL_TEST);
    gl.stencilOp(gl.KEEP, gl.KEEP, gl.REPLACE);
    gl.disable(gl.CULL_FACE);

    gl.useProgram(state.program);
    gl.uniformMatrix4fv(state.uModelView, false, viewerModelViewMatrix(model, width / height, camera));
    gl.uniformMatrix4fv(state.uProjection, false, viewerProjectionMatrix(width / height, viewerCameraDistance(model, width / height, camera)));
    const color = options.modelColor;
    gl.uniform3f(state.uColor, ...[1, 3, 5].map((offset) => Number.parseInt(color.slice(offset, offset + 2), 16) / 255));
    gl.uniform1i(state.uTexture, 0);
    gl.uniform1i(state.uEmissionTexture, 1);
    gl.uniform1i(state.uRampTexture, 2);
    gl.uniform1i(state.uMaskTexture, 3);
    if (state.uNormalTexture != null) gl.uniform1i(state.uNormalTexture, 4);
    if (state.uLayerBaseTex != null) gl.uniform1i(state.uLayerBaseTex, 5);
    if (state.uLayerBumpTex != null) gl.uniform1i(state.uLayerBumpTex, 6);
    if (state.uLayerMaskTex != null) gl.uniform1i(state.uLayerMaskTex, 7);
    if (state.uVoffTex != null) gl.uniform1i(state.uVoffTex, 14);
    if (state.uVoffMask != null) gl.uniform1i(state.uVoffMask, 15);
    if (state.uDetailTexture != null) gl.uniform1i(state.uDetailTexture, 8);
    const identitySt = [1, 1, 0, 0];
    const needsMasks = options.modelEmission && visible.some(({ blend }) => blend?.emission?.maskCh > 1);
    const shadingIndex = !modelOnly && (options.modelGameShading || needsMasks) ? materialShadingIndex(state.materialSource) : null;

    gl.bindBuffer(gl.ARRAY_BUFFER, buffers.position);
    gl.enableVertexAttribArray(state.aPosition);
    gl.vertexAttribPointer(state.aPosition, 3, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, buffers.normal);
    gl.enableVertexAttribArray(state.aNormal);
    gl.vertexAttribPointer(state.aNormal, 3, gl.FLOAT, false, 0, 0);
    for (const [attribute, buffer, width] of [
      [state.aUv, buffers.uv, 2], [state.aUv1, buffers.uv1, 2], [state.aTangent, buffers.tangent, 3],
    ]) {
      if (attribute == null || attribute < 0) continue;
      if (buffer) {
        gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
        gl.enableVertexAttribArray(attribute);
        gl.vertexAttribPointer(attribute, width, gl.FLOAT, false, 0, 0);
      } else {
        gl.disableVertexAttribArray(attribute);
        gl.vertexAttrib3f(attribute, 0, 0, 0);
      }
    }
    if (buffers.index) gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, buffers.index);

    // Opaque and alpha-tested groups first, then transparent ones in render
    // queue order with their own blend factors and depth write, so glass,
    // hair cards and light effects (additive, unlit) composite over the body.
    const transparent = (item) => item.blend && item.blend.src !== undefined;
    const drawRange = (group) => {
      if (buffers.index) {
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, buffers.index);
        gl.drawElements(gl.TRIANGLES, group.count, buffers.indexType, group.start * buffers.indexSize);
      } else {
        gl.drawArrays(gl.TRIANGLES, group.start, group.count);
      }
    };
    const draw = ({ group, blend }) => {
      const isTrans = transparent({ blend });
      const inspection = !modelOnly ? group.inspection : null;
      // Caster-only (_ColorMask 0) effects and overlay-shadow parts without
      // their decal inputs never draw colour.
      // ``pass``: the retail shader has no colour pass (depth-only, screen
      // distortion, projector decal or fog voxelization).
      if (blend?.vfx2?.depthOnly || (blend?.pass && blend.pass !== "dither" && !(blend.pass === "decal" && blend.vfx2?.decal))) return;
      // A shadow-proxy submesh beside colour submeshes of one renderer.
      if (group.casterOnly) return;
      const part = group.object === undefined ? null : model.objects?.[group.object];
      if (part?.kind === "overlay" && !blend?.overlay) return;
      if (blend?.overlay) {
        const { over = 4, hair = 1 } = blend.overlay;
        gl.stencilFunc(gl.EQUAL, over, 20 | (hair ? 8 : 0));
        gl.stencilMask(0);
      } else {
        gl.stencilFunc(gl.ALWAYS, modelStencilFamily(group.material), 0xff);
        gl.stencilMask(isTrans ? 0 : 0xff);
      }
      let texture = !modelOnly && buffers.uv && group.hasUvs !== false ? inspection?.texture || modelGroupTexture(state, group.material, group.textureRel) : null;
      // HGRP Lit-family _BaseColorMap declares the "white" default: a resolved
      // material with no base texture bound samples white, not the debug colour.
      if (!texture && !modelOnly && !inspection && blend?.pbr
        && !(group.textureRel ?? materialBaseTextureIndex(state.materialSource || ASSET_STATE).get(String(group.material || "").toLowerCase()))) {
        texture = modelWhiteTexture(state, gl);
      }
      gl.uniform1f(state.uInspection, inspection ? 1 : 0); gl.uniform1f(state.uChannel, inspection?.channel || 0);
      const pbr = inspection ? null : blend?.pbr;
      const hasUv1 = buffers.uv1 && group.hasUv1 && !inspection;
      gl.uniform4f(state.uUvSets, ...(hasUv1 && pbr?.uvSets || [0, 0, 0]), hasUv1 && blend?.detail?.uv1 ? 1 : 0);
      gl.uniform3f(state.uScatter, ...(pbr?.scatter || [0, 0, 0]));
      gl.uniform4f(state.uUvTransform, ...(inspection ? [...inspection.scale, ...inspection.offset] : pbr?.baseSt || identitySt));
      gl.uniform4f(state.uNormalSt, ...(pbr?.normalSt || identitySt));
      gl.uniform4f(state.uEmissionSt, ...(pbr?.emissionSt || identitySt));
      gl.uniform2f(state.uMirrorOnce, inspection?.sampler.m_WrapU === 3 ? 1 : 0, inspection?.sampler.m_WrapV === 3 ? 1 : 0);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, texture);
      gl.uniform1f(state.uHasTexture, texture ? 1 : 0);
      // HGRP/CharacterNPR ForwardLit with _CHARACTER_FUR_DYE (DXBC): colour =
      // lerp(A, 1 - (1 - A)(1 - dye), _FurDyeIntensity), A = base x _BaseColor.
      // Dyed fur stores a black _BaseColor, so A = 0 and this is dye x intensity.
      const dye = blend?.furDye > 0 ? Math.min(blend.furDye, 1) : 0;
      const tint = dye ? [dye, dye, dye, blend?.tint?.[3] ?? 1] : blend?.tint || [1, 1, 1, 1];
      gl.uniform4f(state.uTint, tint[0], tint[1], tint[2], tint[3]);
      const avatar = blend?.avatar;
      gl.uniform1f(state.uAvatar, avatar ? 1 : 0);
      gl.uniform3f(state.uAvatarBase, ...(avatar?.[0] || [1, 1, 1]));
      gl.uniform3f(state.uAvatarTint, ...(avatar?.[1] || [1, 1, 1]));
      gl.uniform3f(state.uAvatarAdd, ...(avatar?.[2] || [1, 1, 1]));
      const emission = options.modelEmission ? blend?.emission : null;
      const emissionTexture = buffers.uv && group.hasUvs !== false && emission?.textureRel
        ? modelGroupTexture(state, "", emission.textureRel) : null;
      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_2D, emissionTexture);
      gl.uniform1f(state.uHasEmissionTexture, emissionTexture ? 1 : 0);
      // Keep mapped emission off until its map loads, including UV-less groups.
      const emActive = Boolean(emission && (!emission.textureRel || emissionTexture) && (!emission.hgrp || texture));
      gl.uniform3f(state.uEmission, ...(emActive ? emission.color : [0, 0, 0]));
      if (state.uEmissiveCfg != null) {
        const emMode = emActive && emission?.hgrp ? (emission.noMap ? 3 : emission.maskCh ? 2 : 1) : 0;
        gl.uniform3f(state.uEmissiveCfg, emMode, emission?.maskCh || 0, emission?.albedoAffect ?? 1);
        if (emMode === 3) {
          gl.uniform3f(state.uRimColor, ...(emission.rim || [0, 0, 0]));
          gl.uniform3f(state.uRimParams, ...(emission.fresnel || [0, 1, 0]));
        }
        if (emMode === 1) gl.uniformMatrix3fv(state.uEmissionGBA, false, emission.channels?.flat() || [0,0,0, 0,0,0, 0,0,0]);
      }
      gl.uniform1f(state.uAlphaClip, blend?.clip ?? -1);
      if (state.uAlphaNro) gl.uniform1f(state.uAlphaNro, blend?.alphaNro ? 1 : 0);
      if (state.uCrossCard) gl.uniform2f(state.uCrossCard, ...(blend?.crossCard || [0, -1]));
      const shading = !inspection && texture && shadingIndex && (options.modelGameShading || emission?.maskCh > 1)
        ? (group.materialRel || group.exactMaterial ? materialShadingEntry((state.materialSource || ASSET_STATE).relations?.[group.materialRel])
          : shadingIndex.get(String(group.material || "").toLowerCase())) : null;
      gl.activeTexture(gl.TEXTURE2);
      const rampTexture = !options.modelGameShading || !shading?.ramp ? null
        : shading.ramp === WHITE_RAMP ? modelWhiteTexture(state, gl) : modelGroupTexture(state, "", shading.ramp);
      const maskTexture = shading?.mask ? modelGroupTexture(state, "", shading.mask) : null;
      const normalRel = (state.isWebGl2 && options.modelGameShading) || blend?.pbr?.cnt > 0 ? shading?.normal : "";
      const normalTexture = normalRel ? modelGroupTexture(state, "", normalRel) : null;
      gl.activeTexture(gl.TEXTURE2);
      gl.bindTexture(gl.TEXTURE_2D, rampTexture);
      gl.activeTexture(gl.TEXTURE3);
      gl.bindTexture(gl.TEXTURE_2D, maskTexture);
      if (state.uNormalTexture != null) {
        gl.activeTexture(gl.TEXTURE4);
        gl.bindTexture(gl.TEXTURE_2D, normalTexture);
      }
      // Wait for every named map before switching, so a loading ramp/normal does
      // not flash the fallback band.
      const ready = options.modelGameShading && shading && (!shading.ramp || rampTexture) &&
        (!shading.mask || maskTexture) && (!normalRel || normalTexture);
      gl.uniform1f(state.uShading, ready ? shading.mode : 0);
      gl.uniform1f(state.uHasRamp, rampTexture ? 1 : 0);
      if (ready && rampTexture && state.character) bindCharacterLighting(state, shading.character);
      gl.uniform1f(state.uHasMask, maskTexture ? 1 : 0);
      if (state.uHasNormal != null) gl.uniform1f(state.uHasNormal, normalTexture ? 1 : 0);
      if (state.uPbrA != null) {
        gl.uniform4f(state.uPbrA, pbr?.m ?? 0, pbr?.s ?? 1, pbr?.r0 ?? 0, pbr?.r1 ?? 1);
        gl.uniform4f(state.uPbrB, pbr?.ao ?? 1, pbr?.ns ?? 1, pbr?.br ?? 1, pbr?.tc ?? 0);
        gl.uniform2f(state.uPbrC, pbr?.cnt ?? 0, useHdr ? 1 : 0);
        if (state.uNprSpec != null) gl.uniform1f(state.uNprSpec, pbr?.sp ?? 1);
      }
      const vfxInfo = isTrans && !inspection && vfxIndex && !blend?.vfx2 && !blend?.ice
        ? (group.materialRel || group.exactMaterial
          ? materialVfxEntry(String(group.material || "").toLowerCase(), (state.materialSource || ASSET_STATE).relations?.[group.materialRel])
          : vfxIndex.get(String(group.material || "").toLowerCase())) || null
        : null;
      const vfxMaskTex = vfxInfo?.maskRel && buffers.uv && group.hasUvs !== false
        ? modelGroupTexture(state, "", vfxInfo.maskRel)
        : null;
      // Wait for an authored VFX mask texture to finish loading so masked effects never flash as solid cards.
      if (vfxInfo?.maskRel && !vfxMaskTex) return;
      let silkMaskTex = null;
      if (state.uDetailTexture != null) {
        const detail = ready && shading.mode === 2 && !vfxInfo && !(isTrans && blend.dst === 1)
          ? blend?.detail : null;
        const detailTexture = detail?.textureRel && (!detail.uv1 || hasUv1) ? modelGroupTexture(state, "", detail.textureRel) : null;
        gl.activeTexture(gl.TEXTURE8);
        gl.bindTexture(gl.TEXTURE_2D, detailTexture);
        gl.uniform1f(state.uDetailBrightness, detailTexture ? detail.brightness ?? 1 : -1);
        if (detailTexture) {
          gl.uniform4f(state.uDetailSt, ...detail.st);
          gl.uniform4f(state.uDetailParams, ...detail.params);
          gl.uniform4f(state.uDetailOverlay, ...(detail.overlay || [0, 0, 0, 0]));
        }
      }
      if (state.tri?.Cfg) {
        const tri = ready && shading.mode === 2 && !vfxInfo && buffers.uv && group.hasUvs !== false ? blend?.tri : null;
        const triTex = tri && (!tri.uv1 || hasUv1) && (!tri.r || !tri.r[0] || hasUv1)
          ? modelGroupTexture(state, "", tri.textureRel) : null;
        if (triTex) {
          const lin = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
          gl.uniform1i(state.character.FaceMask, 12);
          gl.activeTexture(gl.TEXTURE12);
          gl.bindTexture(gl.TEXTURE_2D, triTex);
          gl.uniform4f(state.tri.St, ...(tri.st || [1, 1, 0, 0]));
          gl.uniform4f(state.tri.Scale, ...tri.scale, tri.r ? tri.r[1] : 1);
          gl.uniform3f(state.tri.Offset, ...tri.offset);
          gl.uniform4fv(state.tri.Col, tri.colors.flatMap((c) => [lin(c[0]), lin(c[1]), lin(c[2]), c[3]]));
          gl.uniform3f(state.tri.Rough, ...tri.rough);
          gl.uniform3f(state.tri.Metal, ...tri.metal);
        }
        gl.uniform4f(state.tri.Cfg, triTex ? 1 : 0, tri?.uv1 ? 1 : 0, tri?.r ? 1 : 0, tri?.r ? tri.r[0] : 0);
      }
      if (state.macro) {
        const mac = ready && shading.mode === 2 && !vfxInfo && buffers.uv && group.hasUvs !== false ? blend?.macro : null;
        const macTex = mac ? modelGroupTexture(state, "", mac.textureRel) : null;
        if (macTex) {
          gl.uniform1i(state.character.Highlight, 13);
          gl.activeTexture(gl.TEXTURE13);
          gl.bindTexture(gl.TEXTURE_2D, macTex);
        }
        gl.uniform3f(state.macro, macTex ? 1 : 0, mac?.scale ?? 1, mac?.ao ?? 0);
      }
      if (state.interior) {
        // HGRP Lit _INTERIOR_PARALLAX: the room map borrows the NPR stroke unit 14.
        const it = ready && shading.mode === 2 && !vfxInfo && buffers.uv && group.hasUvs !== false
          && (!blend?.interior?.p[1] || hasUv1) ? blend?.interior : null;
        const itTex = it ? modelGroupTexture(state, "", it.map) : null;
        if (itTex) {
          gl.uniform1i(state.character.Stroke, 14);
          gl.activeTexture(gl.TEXTURE14);
          gl.bindTexture(gl.TEXTURE_2D, itTex);
        }
        const lin = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
        gl.uniform4fv(state.interior, itTex
          ? [1, it.p[1], it.p[2], it.p[3], it.p[0], it.p[4], it.p[5], it.p[6], ...it.depthColor.slice(0, 3).map(lin), it.depthColor[3]]
          : new Array(12).fill(0));
      }
      if (state.fakeVolume) {
        // HGRP Lit _FAKE_VOLUME: the mask borrows unit 14 (never with an interior room).
        const fvb = blend?.fakeVolume;
        const fvUv1 = fvb && (fvb.crack[4] === 1 || fvb.refr?.[4] === 1);
        const fv = ready && shading.mode === 2 && !vfxInfo && buffers.uv && group.hasUvs !== false
          && (!fvUv1 || hasUv1) ? fvb : null;
        const fvTex = fv ? modelGroupTexture(state, "", fv.mask) : null;
        if (fvTex) {
          gl.uniform1i(state.character.Stroke, 14);
          gl.activeTexture(gl.TEXTURE14);
          gl.bindTexture(gl.TEXTURE_2D, fvTex);
        }
        const lin = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
        const rgb = (c) => c.slice(0, 3).map(lin);
        const r = fv?.refr;
        gl.uniform4fv(state.fakeVolume, fvTex
          ? [1, fv.p[0], fv.p[1], fv.p[2], ...fv.crack.slice(0, 4), ...rgb(fv.crackTint), fv.crack[4],
            ...rgb(fv.base).map((c) => c * fv.base[3]), fv.p[3],
            ...(r ? r.slice(0, 4) : [0, 0, 1, 1]), ...(r ? rgb(fv.refrTint) : [0, 0, 0]), r ? r[4] : 0,
            ...(r ? rgb(fv.scatterAlbedo) : [0, 0, 0]), r ? 1 : 0, ...(r ? rgb(fv.extinction) : [0, 0, 0]),
            fv.csm === false ? 1 : 0,
            ...(fv.dust ? [fv.dust[0], fv.dust[1], fv.dust[2], 1] : [0, 1, 0, 0]),
            ...(fv.dust ? rgb(fv.dustTint) : [0, 0, 0]), 0]
          : new Array(40).fill(0));
      }
      if (state.pup) {
        // CharacterNPR _PUPPET: uv1 band mask; the pattern map reuses unit 13.
        const pup = ready && !vfxInfo && hasUv1 ? blend?.puppet : null;
        const pupTex = pup?.pattern ? modelGroupTexture(state, "", pup.pattern) : null;
        const on = pup && (pup.p[0] === 2 || !pup.pattern || pupTex);
        if (on && pup.p[0] === 1) {
          gl.uniform1i(state.character.Highlight, 13);
          gl.activeTexture(gl.TEXTURE13);
          gl.bindTexture(gl.TEXTURE_2D, pupTex || modelBlackTexture(state, gl));
        }
        const lin = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
        const col = (c) => c ? [lin(c[0]), lin(c[1]), lin(c[2]), c[3]] : [0, 0, 0, 0];
        gl.uniform4fv(state.pup, on
          ? [...pup.p, ...col(pup.base), ...col(pup.tint), ...col(pup.edge), ...pup.st]
          : new Array(24).fill(0));
      }
      if (state.glint) {
        const gt = ready && shading.mode === 2 && !vfxInfo && (blend?.glint?.p[4] !== 2 || hasUv1) ? blend?.glint : null;
        const lin = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
        gl.uniform4fv(state.glint, gt
          ? [1, gt.p[0], gt.p[1], gt.p[2], gt.p[3], gt.p[4], gt.p[5], gt.p[6], ...gt.color.slice(0, 3).map((c) => lin(c) * gt.color[3]), 0]
          : new Array(12).fill(0));
      }
      if (state.litMatcap) {
        // A surface reflection look (jade, glass), so it ignores the emission toggle like parallax glow.
        const lm = ready && !vfxInfo && options.modelGameShading ? blend?.litMatcap : null;
        const lmTex = lm ? modelGroupTexture(state, "", lm.tex) : null;
        if (lmTex) {
          gl.uniform1i(state.character?.Matcap ?? null, 15);
          gl.activeTexture(gl.TEXTURE15);
          gl.bindTexture(gl.TEXTURE_2D, lmTex);
        }
        gl.uniform1f(state.litMatcap, lmTex ? lm.s : 0);
      }
      if (state.matEnv) {
        // CharacterNPR _MATCAP_ENV_REFLECTION_ON; eye materials keep unit 15
        // for their iris matcap and never publish matcapEnv.
        const me = ready && !vfxInfo ? blend?.matcapEnv : null;
        const meTex = me ? modelGroupTexture(state, "", me.tex) : null;
        if (meTex) {
          gl.uniform1i(state.character?.Matcap ?? null, 15);
          gl.activeTexture(gl.TEXTURE15);
          gl.bindTexture(gl.TEXTURE_2D, meTex);
        }
        gl.uniform4f(state.matEnv, ...(meTex ? me.color : [0, 0, 0]), meTex ? 1 : 0);
      }
      if (state.sfr) {
        // CharacterNPR _STYLIZED_FRESNEL; the noise map (default white) uses the
        // detail unit 8, which only HGRP Lit materials bind.
        const sf = ready && !vfxInfo && buffers.uv && group.hasUvs !== false
          && (!sfUsesUv1(blend?.stylized) || hasUv1) ? blend?.stylized : null;
        const noise = sf?.noise ? modelGroupTexture(state, "", sf.noise) : null;
        const on = sf && (!sf.noise || noise);
        if (on) {
          gl.activeTexture(gl.TEXTURE8);
          gl.bindTexture(gl.TEXTURE_2D, noise || modelWhiteTexture(state, gl));
          gl.uniform1f(state.uDetailBrightness, -1);
        }
        const lin = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
        gl.uniform4fv(state.sfr, on
          ? [1, ...sf.p.slice(0, 3), ...sf.p.slice(3, 7), ...sf.color.slice(0, 3).map(lin), sf.color[3],
            ...(sf.st || [1, 1, 0, 0]), ...sf.p.slice(7, 11)]
          : new Array(20).fill(0));
      }
      if (state.vfxs) {
        // CharacterNPR _CHARACTER_VFX_SPECIAL: the main and blend maps take the
        // face SDF/mask units 11/12, so a face material keeps its own maps.
        const cv = ready && !vfxInfo && buffers.uv && group.hasUvs !== false
          && !shading?.character?.sdf && !shading?.character?.faceMask
          && (!(blend?.vfxSpecial?.p[0] || blend?.vfxSpecial?.p[1]) || hasUv1) ? blend?.vfxSpecial : null;
        const maps = cv ? [cv.main, cv.blend].map((rel) => rel ? modelGroupTexture(state, "", rel) : null) : [];
        const on = cv && (!cv.main || maps[0]) && (!cv.blend || maps[1]);
        if (on) {
          gl.uniform1i(state.character.FaceSdf, 11);
          gl.activeTexture(gl.TEXTURE11);
          gl.bindTexture(gl.TEXTURE_2D, maps[0] || modelWhiteTexture(state, gl));
          gl.uniform1i(state.character.FaceMask, 12);
          gl.activeTexture(gl.TEXTURE12);
          gl.bindTexture(gl.TEXTURE_2D, maps[1] || modelBlackTexture(state, gl));
        }
        const lin = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
        const rgb = (c, k = 1) => [lin(c[0]) * k, lin(c[1]) * k, lin(c[2]) * k];
        gl.uniform4fv(state.vfxs, on
          ? [1, cv.p[0], cv.p[1], cv.p[2], ...rgb(cv.color, cv.p[3]), cv.color[3] * cv.p[4],
            ...rgb(cv.blendTint), cv.blendTint[3], ...rgb(cv.fresColor), cv.fresColor[3],
            ...cv.fres, ...cv.mainSt, ...cv.blendSt, cv.p[5], cv.p[6], cv.p[7], cv.p[3], cv.p[8], 0, 0, 0]
          : new Array(36).fill(0));
        // Clear coat mask on unit 12; never on face or VFX-special materials.
        const coat = ready && shading.mode === 1 && !on && !shading?.character?.sdf && !shading?.character?.faceMask
          && buffers.uv && group.hasUvs !== false ? blend?.clearcoat : null;
        const coatTex = coat && (coat.mask ? modelGroupTexture(state, "", coat.mask) : modelWhiteTexture(state, gl));
        if (state.coat != null) {
          if (coatTex) {
            gl.uniform1i(state.character.FaceMask, 12);
            gl.activeTexture(gl.TEXTURE12);
            gl.bindTexture(gl.TEXTURE_2D, coatTex);
          }
          gl.uniform4fv(state.coat, coatTex ? [1, ...coat.p, ...rgb(coat.color), 0] : new Array(8).fill(0));
        }
        if (state.silk != null) {
          // Silk stockings; the Advance mask borrows the layer mask unit 7 (Lit _TWO_BASEMAP only).
          const sk = ready && shading.mode === 1 && !on && buffers.uv && group.hasUvs !== false ? blend?.silk : null;
          const skMask = sk?.mask ? modelGroupTexture(state, "", sk.mask) : null;
          const adv = sk && sk.p[6] > 0.5 && skMask ? 1 : 0;
          // Bound after the layer block, which owns unit 7 by default.
          silkMaskTex = adv ? skMask : null;
          gl.uniform4fv(state.silk, sk
            ? [1, sk.p[0], sk.p[1], sk.p[2], ...rgb(sk.dry), sk.p[3], ...rgb(sk.color), sk.p[4], sk.p[5], adv, 0, 0]
            : new Array(16).fill(0));
        }
      }
      if (state.px) {
        // Emission-like: follows the "Show emission" toggle.
        const px = options.modelEmission && !vfxInfo && buffers.uv && group.hasUvs !== false
          && (state.isWebGl2 && options.modelGameShading) ? blend?.parallax : null;
        const pxUv1 = !px || ((!px.p[6] && !px.mask) || hasUv1);
        const pxTex = px && pxUv1 ? [px.height, px.noise, px.mask].map((rel) => rel ? modelGroupTexture(state, "", rel) : null) : null;
        const pxReady = Boolean(pxTex && pxTex[0] && pxTex[1] && (!px.mask || pxTex[2]));
        if (pxReady) {
          const lin = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
          const u = state.character;
          [u.SpecRamp, u.SkinLut, u.FaceSdf].forEach((loc, k) => gl.uniform1i(loc, 9 + k));
          pxTex.forEach((tex, k) => { if (tex) { gl.activeTexture(gl.TEXTURE9 + k); gl.bindTexture(gl.TEXTURE_2D, tex); } });
          gl.uniform4f(state.px.A, ...px.p.slice(0, 4));
          gl.uniform4f(state.px.B, px.p[4], px.p[5], px.p[6], px.p[7]);
          gl.uniform3f(state.px.Color, ...px.color.map(lin));
          gl.uniform3f(state.px.Dark, ...px.dark.map(lin));
        }
        gl.uniform4f(state.px.Cfg, pxReady ? 1 : 0, pxReady && px.mask ? 1 : 0, 0, 0);
      }
      if (state.uLayerCfg != null) {
        const lay = !vfxInfo && ready && shading.mode === 2 && buffers.uv && group.hasUvs !== false ? blend?.layer : null;
        const layBase = lay?.baseRel ? modelGroupTexture(state, "", lay.baseRel) : null;
        const layBump = lay?.bumpRel ? modelGroupTexture(state, "", lay.bumpRel) : null;
        const layMask = lay?.src === 1 && lay.maskRel ? modelGroupTexture(state, "", lay.maskRel) : null;
        const layReady = Boolean(lay && layBase && layBump && (lay.src !== 1 || layMask));
        gl.activeTexture(gl.TEXTURE5);
        gl.bindTexture(gl.TEXTURE_2D, layReady ? layBase : null);
        gl.activeTexture(gl.TEXTURE6);
        gl.bindTexture(gl.TEXTURE_2D, layReady ? layBump : null);
        gl.activeTexture(gl.TEXTURE7);
        gl.bindTexture(gl.TEXTURE_2D, vfxMaskTex || (layReady ? layMask : null));
        if (layReady) {
          gl.uniform4f(state.uLayerCfg, 1, lay.src ?? 0, lay.ht ?? 0, lay.ns ?? 1);
          gl.uniform4f(state.uLayerSt, ...(lay.st || [1, 1, 0, 0]));
          gl.uniform3f(state.uLayerTop, ...(lay.top || [0, 0.5, 0.5]));
          gl.uniform4f(state.uLayerTint, ...(lay.tint || [1, 1, 1, 1]));
        } else {
          gl.uniform4f(state.uLayerCfg, 0, 0, 0, 1);
        }
      }
      if (silkMaskTex) {
        gl.activeTexture(gl.TEXTURE7);
        gl.bindTexture(gl.TEXTURE_2D, silkMaskTex);
      }
      if (state.uv2c) {
        // CharacterNPR _UV2_COLOR: the uv1 mask borrows the layer bump unit 6,
        // which only HGRP Lit _TWO_BASEMAP materials use.
        const u2 = ready && !vfxInfo && hasUv1 ? blend?.uv2Color : null;
        const u2Tex = u2 ? modelGroupTexture(state, "", u2.mask) : null;
        if (u2Tex) {
          gl.activeTexture(gl.TEXTURE6);
          gl.bindTexture(gl.TEXTURE_2D, u2Tex);
        }
        const lin = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
        gl.uniform4fv(state.uv2c, u2Tex
          ? [1, u2.p[0], 0, 0, ...u2.root.map(lin), 0, ...u2.depth.map(lin), 0]
          : new Array(12).fill(0));
      }
      if (state.fur) {
        // CharacterNPR fur shells: noise on the layer bump unit 6, direction map on the
        // layer mask unit 7 (both otherwise HGRP Lit _TWO_BASEMAP, UV2 colour or silk).
        const fu = ready && !vfxInfo && hasUv1 && buffers.uv && group.hasUvs !== false
          && !blend?.uv2Color && !blend?.silk ? blend?.fur : null;
        const fuNoise = fu ? modelGroupTexture(state, "", fu.noise) : null;
        const fuDir = fuNoise && fu.dir ? modelGroupTexture(state, "", fu.dir) : null;
        if (fuNoise) {
          gl.activeTexture(gl.TEXTURE6);
          gl.bindTexture(gl.TEXTURE_2D, fuNoise);
          if (fuDir) {
            gl.activeTexture(gl.TEXTURE7);
            gl.bindTexture(gl.TEXTURE_2D, fuDir);
          }
        }
        const lin = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
        gl.uniform4fv(state.fur, fuNoise
          ? [1, fu.p[0], fu.p[1], fuDir ? 1 : 0, fu.p[2], fu.p[3], fu.p[4], fu.p[5],
            fu.p[6], fu.p[7], fu.p[8], fu.p[9], ...fu.st, fu.p[10], ...fu.color.map(lin), 0]
          : new Array(20).fill(0));
      }
      if (state.cpx) {
        // CharacterNPR _PARALLAX_MAP: the height map borrows the layer unit 5,
        // which only HGRP Lit _TWO_BASEMAP materials use.
        const cp = ready && !vfxInfo && buffers.uv && group.hasUvs !== false ? blend?.characterParallax : null;
        const cpTex = cp ? modelGroupTexture(state, "", cp.tex) : null;
        if (cpTex) {
          gl.activeTexture(gl.TEXTURE5);
          gl.bindTexture(gl.TEXTURE_2D, cpTex);
        }
        const lin = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
        gl.uniform4fv(state.cpx, cpTex
          ? [cp.p[0], cp.p[1], cp.p[4], 1, ...cp.color.map(lin), cp.p[3], ...(cp.st || [1, 1, 0, 0])]
          : new Array(12).fill(0));
      }
      if (state.uVfxCfg != null) {
        if (vfxInfo) {
          const maskMode = vfxMaskTex ? (vfxInfo.maskRedAlpha ? 2 : 1) : 0;
          gl.uniform4f(state.uVfxCfg, 1, vfxInfo.mainRedAlpha, maskMode, vfxInfo.maskClamp);
        } else {
          gl.uniform4f(state.uVfxCfg, 0, 0, 0, 0);
        }
      }
      // HGRP VFX mesh fragment (published ``vfx2``) and character overlay
      // shadows (``overlay``): their own samplers on units 0/5/6/7.
      const vfx2 = state.uV2A != null && !inspection && buffers.uv && group.hasUvs !== false ? blend?.vfx2 : null;
      const overlay = state.uOverlay != null && !inspection ? blend?.overlay : null;
      if (state.uV2A != null) {
        gl.uniform2f(state.uOverlay, overlay ? 1 : 0, overlay?.gray ?? 0);
        gl.uniform4f(state.uV2A, 0, 0, 0, 1);
        if (state.uV2SC != null) gl.uniform4f(state.uV2SC, 0, 0, 0, 0);
      }
      if (state.voff) gl.uniform4fv(state.voff, new Float32Array(20));
      if (state.uVlb != null) {
        const vlb = !inspection && buffers.uv ? blend?.vlb : null;
        const lin = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
        gl.uniform4fv(state.uVlb, vlb ? [
          1, vlb.bm, vlb.fp, vlb.lq, ...vlb.al, lin(vlb.c[0]), lin(vlb.c[1]), lin(vlb.c[2]), vlb.c[3],
          ...vlb.cone, ...vlb.fwd, ...vlb.fall, vlb.apex, ...vlb.tilt, 0,
        ] : new Float32Array(28));
      }
      if (state.uFvf != null) {
        const fvf = !inspection && part?.fogBox ? blend?.fvf : null;
        const lin = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
        gl.uniform4fv(state.uFvf, fvf ? [
          fvf.c[3], 0, 0, 1, ...fvf.a, ...fvf.h, ...fvf.n, 0, 0,
          lin(fvf.c[0]), lin(fvf.c[1]), lin(fvf.c[2]), 0,
        ] : new Float32Array(20));
        if (fvf) gl.uniformMatrix4fv(state.uFogBox, false, part.fogBox);
      }
      if (vfx2) {
        // Decal relief maps ride the blend/disturb/normal slots (units 5, 6, 4);
        // a decal publishes none of those three.
        const par = vfx2.decal ? vfx2.par : null;
        const slots = par
          ? [vfx2.main, vfx2.mask, { rel: par.depth }, par.crack ? { rel: par.crack } : null, par.noise]
          : [vfx2.main, vfx2.mask, vfx2.blend, vfx2.dist, vfx2.nrm];
        const maps = slots.map((sample) => (sample?.rel ? modelGroupTexture(state, "", sample.rel) : null));
        const stex = vfx2.stex?.t || [];
        // A compiled _SAMPLE_TEXn slot without a texture samples its "white" default.
        const stexMaps = stex.map((sample) => (sample.rel ? modelGroupTexture(state, "", sample.rel) : modelWhiteTexture(state, gl)));
        // Wait for every authored sampler so effects never flash as solid cards.
        if (slots.some((sample, k) => sample?.rel && !maps[k]) || stexMaps.some((map) => !map)) return;
        const vo = state.voff ? vfx2.voff : null;
        if (vo) {
          // VFXBaseV2 vertex offset (index.py _vfx2_vertex_offset): offset and mask maps on
          // the NPR-only units 14 and 15 ("white" defaults when unbound).
          const voTex = vo.tex ? modelGroupTexture(state, "", vo.tex) : modelWhiteTexture(state, gl);
          const voMask = vo.mask ? modelGroupTexture(state, "", vo.mask) : modelWhiteTexture(state, gl);
          if (!voTex || !voMask) return;
          gl.activeTexture(gl.TEXTURE14);
          gl.bindTexture(gl.TEXTURE_2D, voTex);
          gl.activeTexture(gl.TEXTURE15);
          gl.bindTexture(gl.TEXTURE_2D, voMask);
          gl.uniform4fv(state.voff, [vo.p[0], vo.p[1], vo.p[2], vo.p[3], vo.p[4], vo.p[5], vo.p[6], 0,
            ...(vo.dir || [0, 0, 0]), 0, ...(vo.st || [1, 1, 0, 0]), ...(vo.mst || [1, 1, 0, 0])]);
        }
        // _SAMPLE_TEXn chain: samplers on units 2, 3, 5, 6, 7, 8 (fixed slots unused).
        const stexUnits = [gl.TEXTURE2, gl.TEXTURE3, gl.TEXTURE5, gl.TEXTURE6, gl.TEXTURE7, gl.TEXTURE8];
        // An unbound _MainTex/_MaskTex is the shader's declared "white" default.
        for (const k of [0, 1]) if (!maps[k]) maps[k] = modelWhiteTexture(state, gl);
        [[gl.TEXTURE0, 0], [gl.TEXTURE7, 1], [gl.TEXTURE5, 2], [gl.TEXTURE6, 3]].forEach(([unit, k]) => {
          gl.activeTexture(unit);
          gl.bindTexture(gl.TEXTURE_2D, maps[k]);
        });
        if (maps[4]) {
          gl.activeTexture(gl.TEXTURE4);
          gl.bindTexture(gl.TEXTURE_2D, maps[4]);
        }
        gl.uniform4f(state.uV2Nrm, maps[4] && !par ? 1 : 0, vfx2.nrm?.s ?? 1, vfx2.exp?.[0] ?? 1, vfx2.exp?.[1] ?? 0);
        if (state.uV2Dec != null) {
          const linD = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
          // Unbound crack mask / noise: the shader's declared "white" defaults.
          for (const [k, unit] of [[3, gl.TEXTURE6], [4, gl.TEXTURE4]]) {
            if (!par || maps[k]) continue;
            gl.activeTexture(unit);
            gl.bindTexture(gl.TEXTURE_2D, modelWhiteTexture(state, gl));
          }
          gl.uniform4f(state.uV2Dec, vfx2.decal ? 1 : 0, par ? 1 : 0, par?.s ?? 0, par ? par.ni ?? 1 : 0);
          gl.uniform3f(state.uV2DecC, ...(par?.cc || [0, 0, 0]).map(linD));
          gl.uniform3f(state.uV2DecN, ...(par?.nc || [0, 0, 0]).map(linD));
        }
        if (state.uV2Lit != null) gl.uniform2f(state.uV2Lit, vfx2.lit != null ? 1 : 0, vfx2.lit ?? 0);
        gl.uniform1f(state.uHasTexture, maps[0] ? 1 : 0);
        const uvs = [];
        for (const sample of [...slots, ...stex]) uvs.push(...(sample?.st || identitySt), ...(sample?.rot || [1, 0, 0, 1]), ...[0, 1, 2, 3].map((i) => (sample?.w || [1, 0, 0, 0])[i] ?? 0));
        gl.uniform4fv(state.uV2Uv, uvs);
        if (state.uV2SC != null) {
          const sc = vfx2.stex;
          if (sc && stex.length) {
            stexMaps.forEach((map, i) => {
              gl.activeTexture(stexUnits[i]);
              gl.bindTexture(gl.TEXTURE_2D, map);
            });
            const ks = [];
            for (const sample of stex) {
              const k = sample.k || [0, 0, 0, 0, 0, 0];
              ks.push(k[0], k[1], k[2], k[3], k[4], k[5], sample.a ? 1 : 0, sample.ud ?? 0);
            }
            const d = sc.d || [];
            const w = sc.w || [];
            const dis = sc.dis || [];
            const linS = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
            const ti = vfx2.ti ?? 1;
            gl.uniform4f(state.uV2SC, stex.length, d[9] ?? 0, w[4] ?? 0, w[0] ?? 0);
            gl.uniform4fv(state.uV2SK, ks);
            gl.uniform4fv(state.uV2SD, [d[0] ?? 0, d[1] ?? 0, d[2] ?? 0, 0, d[3] ?? 0, d[4] ?? 0, d[5] ?? 0, 0, d[6] ?? 0, d[7] ?? 0, d[8] ?? 0, 0]);
            gl.uniform4f(state.uV2SW, w[1] ?? 1, w[2] ?? 0, w[3] ?? 0, 0);
            gl.uniform4fv(state.uV2SDis, [dis[0] ?? 0, dis[1] ?? 0, dis[2] ?? 1, dis[3] ?? 0,
              linS(dis[4] ?? 0) * ti, linS(dis[5] ?? 0) * ti, linS(dis[6] ?? 0) * ti, 0]);
          }
        }
        const scr = vfx2.scr || [0, 1, 0];
        const vw = gl.drawingBufferWidth || 1;
        const vh = gl.drawingBufferHeight || 1;
        gl.uniform4f(state.uV2Screen, scr[0], scr[1], scr[2], vh / vw);
        gl.uniform2f(state.uV2Viewport, vw, vh);
        const lin = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
        const t = vfx2.tint || [1, 1, 1, 1];
        gl.uniform4f(state.uV2A, 1, vfx2.mainA ?? 0, vfx2.mode ?? 0, vfx2.pa ?? 1);
        gl.uniform4f(state.uV2Tint, lin(t[0]) * vfx2.ti, lin(t[1]) * vfx2.ti, lin(t[2]) * vfx2.ti, t[3] * (vfx2.ta ?? 1));
        gl.uniform4f(state.uV2Opt, vfx2.mask ? 1 : 0, vfx2.mask?.a ?? 0, vfx2.blend ? 1 : 0, vfx2.blend?.a ?? 0);
        const bt = vfx2.blend?.tint || vfx2.stex?.bt || [1, 1, 1, 1];
        gl.uniform4f(state.uV2BlendTint, lin(bt[0]), lin(bt[1]), lin(bt[2]), bt[3] ?? 1);
        const dist = vfx2.dist;
        gl.uniform4f(state.uV2Dist, dist ? 1 : 0, dist?.n ?? 0, dist?.bi ?? 0, dist?.use?.[2] ?? 0);
        gl.uniform4f(state.uV2DistI, dist?.i?.[0] ?? 0, dist?.i?.[1] ?? 0, dist?.use?.[0] ?? 0, dist?.use?.[1] ?? 0);
        const fres = vfx2.fres;
        gl.uniform4f(state.uV2Fres, fres?.[4] ?? 0, fres ? Math.max(fres[5], 1e-4) : 0, fres?.[6] ?? 0, fres?.[7] ?? 1);
        gl.uniform4f(state.uV2FresColor, ...(fres ? [lin(fres[0]), lin(fres[1]), lin(fres[2]), fres[3]] : [0, 0, 0, 0]));
        const hg = [];
        for (const band of [vfx2.hg?.[0], vfx2.hg?.[1]]) {
          if (band) hg.push(band[0], band[1], band[2], band[3], band[4], band[5], 1, 0, lin(band[6]), lin(band[7]), lin(band[8]), band[9]);
          else hg.push(0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0);
        }
        gl.uniform4fv(state.uV2Hg, hg);
        const emis = vfx2.emis;
        const emisMap = emis?.rel ? modelGroupTexture(state, "", emis.rel) : null;
        if (emisMap) {
          gl.activeTexture(gl.TEXTURE1);
          gl.bindTexture(gl.TEXTURE_2D, emisMap);
        }
        const ec = emis?.color || [0, 0, 0, 0];
        gl.uniform4f(state.uV2Emis, lin(ec[0]), lin(ec[1]), lin(ec[2]), emisMap ? 1 : 0);
        gl.uniform4fv(state.uV2EmisSt, emis?.st || identitySt);
        const dither = blend.pass === "dither" ? blend.dither || [1, 0, 0.04] : null;
        gl.uniform4f(state.uV2Out, blend.src === 5 && blend.dst === 1 ? 1 : 0, dither ? 1 : 0,
          dither ? dither[0] : 1, dither ? (dither[1] ? 1 + dither[2] : 0) : 0);
      }
      const ice = !vfx2 && state.uV2A != null && !inspection && buffers.uv && group.hasUvs !== false ? blend?.ice : null;
      if (ice) {
        const slots = [ice.main, ice.dis?.rel ? ice.dis : null, null, ice.nre];
        const maps = slots.map((sample) => (sample?.rel ? modelGroupTexture(state, "", sample.rel) : null));
        if (slots.some((sample, k) => sample?.rel && !maps[k])) return;
        [[gl.TEXTURE0, 0], [gl.TEXTURE7, 1], [gl.TEXTURE6, 3]].forEach(([unit, k]) => {
          gl.activeTexture(unit);
          gl.bindTexture(gl.TEXTURE_2D, maps[k]);
        });
        gl.uniform1f(state.uHasTexture, maps[0] ? 1 : 0);
        const uvs = [];
        for (const sample of slots) uvs.push(...(sample?.st || identitySt), 1, 0, 0, 1, 1, 0, 0, 0);
        gl.uniform4fv(state.uV2Uv, uvs);
        const lin = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
        const t = ice.tint || [1, 1, 1, 1];
        const em = ice.em || [0, 0, 0];
        gl.uniform4f(state.uV2A, 2, 0, 0, 1);
        gl.uniform4f(state.uV2Tint, lin(t[0]), lin(t[1]), lin(t[2]), ice.ta ?? 1);
        gl.uniform4f(state.uV2Opt, maps[3] ? 1 : 0, maps[1] ? 1 : 0, ice.dis ? 1 : 0, ice.dis?.off ?? 0);
        gl.uniform4f(state.uV2BlendTint, lin(em[0]), lin(em[1]), lin(em[2]), ice.ns ?? 1);
        const fres = ice.fres;
        gl.uniform4f(state.uV2Fres, fres?.[4] ?? 0, fres ? fres[5] : 0, fres?.[6] ?? 0, fres?.[7] ?? 0);
        gl.uniform4f(state.uV2FresColor, ...(fres ? [lin(fres[0]), lin(fres[1]), lin(fres[2]), fres[3]] : [0, 0, 0, 0]));
      }
      const proxy = !vfx2 && !ice && state.uV2A != null && !inspection && buffers.uv && group.hasUvs !== false
        ? blend?.proxy : null;
      if (proxy) {
        const lin = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
        const [b, t, f] = [proxy.base, proxy.tint, proxy.fres];
        gl.uniform4f(state.uV2A, 3, 0, 0, 1);
        gl.uniform4f(state.uV2Tint, lin(b[0]), lin(b[1]), lin(b[2]), b[3]);
        gl.uniform4f(state.uV2BlendTint, lin(t[0]), lin(t[1]), lin(t[2]), proxy.p[0]);
        gl.uniform4f(state.uV2FresColor, lin(f[0]), lin(f[1]), lin(f[2]), 1);
        gl.uniform4f(state.uV2Fres, proxy.p[1], proxy.p[2], 0, 0);
      }
      // HGRP/Erosion: lit like scenery PBR, so it follows the game-shading toggle.
      const erosion = !vfx2 && !ice && !proxy && state.uEroP != null && state.character && !inspection
        && options.modelGameShading && buffers.uv && group.hasUvs !== false ? blend?.erosion : null;
      if (erosion) {
        const dyn = Boolean(erosion.dyn);
        const maps = [erosion.nro, erosion.mix, erosion.noise, erosion.detail, erosion.ramp,
          ...(dyn ? [erosion.lut, erosion.matcap] : [])]
          .map((rel) => rel ? modelGroupTexture(state, "", rel) : null);
        if (dyn && maps[0] && maps[1] && maps[5]) {
          const lin = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
          const u = state.character;
          [u.SpecRamp, u.SkinLut, u.FaceSdf, u.FaceMask, u.Highlight, u.Stroke, u.Matcap].forEach((loc, k) => {
            gl.uniform1i(loc, 9 + k);
            gl.activeTexture(gl.TEXTURE9 + k);
            gl.bindTexture(gl.TEXTURE_2D, maps[k]);
          });
          gl.uniform4f(state.uV2A, 5, 0, 0, 1);
          gl.uniform4fv(state.uEroP, [...erosion.p, 0, maps[2] ? 1 : 0, maps[3] ? 1 : 0, maps[4] ? 1 : 0, maps[6] ? 1 : 0,
            ...erosion.ripple.flat()]);
          gl.uniform3fv(state.uEroC, ["base", "tint", "top", "bottom", "rtop", "rbot"]
            .flatMap((key) => (erosion[key] || [1, 1, 1]).map(lin)));
        } else if (!dyn && maps[0] && maps[1]) {
          const lin = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
          const u = state.character;
          [u.SpecRamp, u.SkinLut, u.FaceSdf, u.FaceMask, u.Highlight].forEach((loc, k) => {
            gl.uniform1i(loc, 9 + k);
            gl.activeTexture(gl.TEXTURE9 + k);
            gl.bindTexture(gl.TEXTURE_2D, maps[k]);
          });
          gl.uniform4f(state.uV2A, 4, 0, 0, 1);
          gl.uniform4fv(state.uEroP, [...erosion.p, maps[2] ? 1 : 0, maps[3] ? 1 : 0, maps[4] ? 1 : 0]);
          gl.uniform3fv(state.uEroC, ["base", "metal", "tint", "edge", "top", "bottom"]
            .flatMap((key) => (erosion[key] || [1, 1, 1]).map(lin)));
        }
      }
      const additive = isTrans && blend.dst === 1;
      gl.uniform1f(state.uEffect, additive ? 1 : 0);
      if (useHdr && !isTrans) {
        gl.uniform1f(state.uPremultiply, -1);
      } else {
        gl.uniform1f(state.uPremultiply, isTrans && blend.src === 1 && !additive ? 1 : 0);
      }
      const cull = blend?.cull;
      const shell = isTrans && blend.outline && state.character && !inspection ? blend.outline : null;
      if (shell) {
        // HGRP/Effect/VFXCharacterOutline: flat tint shell, no texture.
        const u = state.character;
        const lin = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
        const t = blend.tint || [1, 1, 1, 1];
        const a = Math.min(1, Math.max(0, t[3] * (shell.a ?? 1)));
        const k = Math.min(1000, shell.i ?? 1) * a;
        gl.uniform4f(u.FlatColor, lin(t[0]) * k, lin(t[1]) * k, lin(t[2]) * k, Math.max(a, 1e-4));
        gl.uniform1i(u.UseOutlineMask, false);
        gl.uniform2f(u.Viewport, gl.drawingBufferWidth, gl.drawingBufferHeight);
        gl.uniform2f(u.OutlineFx, shell.far ?? 100, 50.265476);
        gl.uniform4f(u.Outline, 10 * (shell.w ?? 0.05), shell.z ?? 0, 0, 0);
        if (cull === 1 || cull === 2) {
          gl.enable(gl.CULL_FACE);
          gl.cullFace(cull === 1 ? gl.FRONT : gl.BACK);
        } else {
          gl.disable(gl.CULL_FACE);
        }
        gl.stencilMask(0);
        drawRange(group);
        gl.uniform4f(u.Outline, 0, 0, 0, 0);
        gl.uniform2f(u.OutlineFx, 0, 0);
        gl.uniform4f(u.FlatColor, 0, 0, 0, 0);
        return;
      }
      if (cull === 1 || cull === 2) {
        gl.enable(gl.CULL_FACE);
        gl.cullFace(cull === 1 ? gl.FRONT : gl.BACK);
      } else {
        gl.disable(gl.CULL_FACE);
      }
      if (isTrans && !blend.zw && blend.dst !== 1) {
        // Without depth writes, rear faces must blend before front faces.
        // Keep queue/material ranges intact; reorder only this draw's triangles.
        const order = modelTriangleDepthOrder(model, group, viewerModelViewMatrix(model, width / height, camera));
        if (buffers.index) {
          const IndexArray = buffers.indexSize === 2 ? Uint16Array : Uint32Array;
          const sorted = new IndexArray(group.count);
          for (let i = 0; i < order.length; i += 1) {
            const start = order[i];
            sorted.set(model.indices.subarray(start, start + 3), i * 3);
          }
          buffers.sortedIndex ||= gl.createBuffer();
          gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, buffers.sortedIndex);
          gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, sorted, gl.DYNAMIC_DRAW);
          gl.drawElements(gl.TRIANGLES, sorted.length, buffers.indexType, 0);
        } else {
          // Expanded vertices preserve the original index offsets.
          for (const start of order) gl.drawArrays(gl.TRIANGLES, start, 3);
        }
      } else {
        drawRange(group);
        const character = ready && state.character && !isTrans ? shading.character : null;
        if (character?.cfg.outline) {
          const u = state.character;
          const mask = character.outlineMask ? modelGroupTexture(state, "", character.outlineMask) : null;
          if (character.cfg.outlineMask && !mask) return;
          gl.stencilMask(0);
          // One vertex sampler in addition to the 16 fragment samplers.
          if (mask) {
            gl.activeTexture(gl.TEXTURE16);
            gl.bindTexture(gl.TEXTURE_2D, mask);
            gl.uniform1i(u.OutlineMask, 16);
          }
          gl.uniform1i(u.UseOutlineMask, Boolean(mask));
          gl.uniform2f(u.Viewport, gl.drawingBufferWidth, gl.drawingBufferHeight);
          gl.uniform4f(u.Outline, ...character.cfg.outline);
          const ot = character.cfg.outlineTint;
          const otLin = (c) => (c <= 0.04045 ? c / 12.92 : c <= 1 ? ((c + 0.055) / 1.055) ** 2.4 : c ** 2.2);
          gl.uniform4f(u.OutlineTint, ...(ot ? [...ot.map(otLin), 1] : [0, 0, 0, 0]));
          // CharacterOutline: Cull Front, ZTest Less, whatever the material's
          // own _Cull (two-sided cloth would otherwise paint the whole shell).
          gl.enable(gl.CULL_FACE);
          gl.cullFace(gl.FRONT);
          gl.depthFunc(gl.LESS);
          drawRange(group);
          gl.depthFunc(gl.LEQUAL);
          gl.cullFace(gl.BACK);
          gl.uniform4f(u.Outline, 0, 0, 0, 0);
        }
      }
    };
    for (const item of visible) if (!transparent(item)) draw(item);
    const layered = visible.filter(transparent).sort((a, b) => (a.blend.q ?? 3000) - (b.blend.q ?? 3000));
    if (layered.length) {
      gl.enable(gl.BLEND);
      for (const item of layered) {
        if (useHdr) {
          const additive = item.blend.dst === 1;
          const dstRgb = additive ? gl.ONE : modelBlendFactor(gl, item.blend.dst);
          gl.blendFuncSeparate(gl.ONE, dstRgb, additive ? gl.ZERO : gl.ONE, additive ? gl.ONE : gl.ONE_MINUS_SRC_ALPHA);
        } else {
          const additive = item.blend.dst === 1;
          gl.blendFunc(additive ? gl.ONE : modelBlendFactor(gl, item.blend.src), additive ? gl.ONE : modelBlendFactor(gl, item.blend.dst));
        }
        if (item.blend.vfx2 || item.blend.ice || item.blend.overlay || item.blend.vlb) {
          // Authored [_SrcBlend][_DstBlend]; overlays are Blend Zero SrcColor.
          const src = item.blend.overlay ? gl.ZERO : modelBlendFactor(gl, item.blend.src);
          const dst = item.blend.overlay ? gl.SRC_COLOR : modelBlendFactor(gl, item.blend.dst);
          if (item.blend.overlay) gl.blendFuncSeparate(src, dst, gl.ZERO, gl.ONE);
          else gl.blendFuncSeparate(src, dst, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
        }
        gl.depthMask(Boolean(item.blend.zw));
        draw(item);
      }
      gl.depthMask(true);
      gl.disable(gl.BLEND);
      gl.disable(gl.CULL_FACE);
    }
    gl.stencilMask(0xff);
    gl.disable(gl.STENCIL_TEST);
    gl.depthFunc(gl.LESS);
    if (useHdr) state.hdr.end(background);
  }

  // Stencil family that HGRP character forward passes write (ReadMask 20):
  // eye/iris/brow 20, hair 4 plus the viewer's hair bit 8, everything else 4.
  // The family is read from the material name, not the shader.
  function modelStencilFamily(material) {
    const name = String(material || "");
    if (/(?:^|_)(?:eye|eyes|iris|brow|eyebrow)(?:_|\d|$)/i.test(name)) return 20;
    if (/(?:^|_)hair(?:_|\d|$)/i.test(name)) return 12;
    return 4;
  }

  function modelGroupHidden(model, group) {
    const object = group.object === undefined ? null : model.objects?.[group.object];
    return Boolean(object) && !modelObjectShown(model, object);
  }

  function modelTriangleDepthOrder(model, group, matrix) {
    const triangles = [];
    const positions = model.positions;
    for (let start = group.start; start < group.start + group.count; start += 3) {
      let depth = 0;
      for (let k = 0; k < 3; k += 1) {
        const vertex = model.indices[start + k] * 3;
        depth += matrix[2] * positions[vertex] + matrix[6] * positions[vertex + 1]
          + matrix[10] * positions[vertex + 2];
      }
      triangles.push({ start, depth });
    }
    // Camera-space Z is negative ahead of the eye: smaller means farther.
    triangles.sort((a, b) => a.depth - b.depth || a.start - b.start);
    return triangles.map((triangle) => triangle.start);
  }

  // A part draws when its own switch is on and it belongs to the selected LOD;
  // changing the LOD leaves every switch as the user set it.
  function modelObjectShown(model, object) {
    const selected = model.lod === "best" ? object.bestLod : model.lod;
    return object.visible !== false && (object.lod === null || selected === null || selected === undefined || object.lod === selected);
  }

  // Software fallback for browsers without WebGL: painter-sorted triangles,
  // sampled down to CANVAS_TRIANGLE_LIMIT.
  function renderModelCanvas2d(model, { width, height, dpr }, viewer) {
    const { ctx } = viewer;
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = normalizePreviewBackground(ASSET_STATE.previewBackground);
    ctx.fillRect(0, 0, width, height);

    const mv = viewerModelViewMatrix(model, width / height, viewer.camera);
    const focal = (height * 0.5) / VIEWER_FOV_TAN;
    const vertexCount = model.vertexCount;
    const screen = new Float32Array(vertexCount * 3);
    const pos = model.positions;
    for (let i = 0; i < vertexCount; i += 1) {
      const x = pos[i * 3];
      const y = pos[i * 3 + 1];
      const z = pos[i * 3 + 2];
      const vx = mv[0] * x + mv[4] * y + mv[8] * z + mv[12];
      const vy = mv[1] * x + mv[5] * y + mv[9] * z + mv[13];
      const vz = mv[2] * x + mv[6] * y + mv[10] * z + mv[14];
      const depth = Math.max(0.05, -vz);
      screen[i * 3] = width * 0.5 + (vx / depth) * focal;
      screen[i * 3 + 1] = height * 0.5 - (vy / depth) * focal;
      screen[i * 3 + 2] = vz;
    }

    const indices = model.indices;
    const triangleCount = indices.length / 3;
    const stride = Math.max(1, Math.ceil(triangleCount / CANVAS_TRIANGLE_LIMIT));
    const shown = new Uint8Array(triangleCount).fill(1);
    for (const group of model.groups || []) {
      if (modelGroupHidden(model, group)) shown.fill(0, group.start / 3, (group.start + group.count) / 3);
    }
    const order = [];
    for (let t = 0; t < triangleCount; t += stride) if (shown[t]) order.push(t);
    const faceDepth = new Float32Array(triangleCount);
    for (const t of order) {
      faceDepth[t] = screen[indices[t * 3] * 3 + 2] + screen[indices[t * 3 + 1] * 3 + 2] + screen[indices[t * 3 + 2] * 3 + 2];
    }
    order.sort((a, b) => faceDepth[a] - faceDepth[b]);

    const color = viewer.options?.modelColor || ASSET_STATE.modelColor;
    const baseColor = [1, 3, 5].map((offset) => Number.parseInt(color.slice(offset, offset + 2), 16));
    const scale = viewer.camera?.frame?.scale ?? model.scale;
    const nrm = model.normals;
    for (const t of order) {
      const a = indices[t * 3];
      const b = indices[t * 3 + 1];
      const c = indices[t * 3 + 2];
      // View-space z of the averaged vertex normal approximates facing.
      const nx = nrm[a * 3] + nrm[b * 3] + nrm[c * 3];
      const ny = nrm[a * 3 + 1] + nrm[b * 3 + 1] + nrm[c * 3 + 1];
      const nz = nrm[a * 3 + 2] + nrm[b * 3 + 2] + nrm[c * 3 + 2];
      const vz = mv[2] * nx + mv[6] * ny + mv[10] * nz;
      const vy = mv[1] * nx + mv[5] * ny + mv[9] * nz;
      const len = Math.hypot(nx, ny, nz) * scale || 1;
      const light = clamp(0.3 + Math.abs(vz / len) * 0.5 + (vy / len) * 0.15, 0.15, 0.95);
      ctx.beginPath();
      ctx.moveTo(screen[a * 3], screen[a * 3 + 1]);
      ctx.lineTo(screen[b * 3], screen[b * 3 + 1]);
      ctx.lineTo(screen[c * 3], screen[c * 3 + 1]);
      ctx.closePath();
      ctx.fillStyle = `rgb(${Math.round(baseColor[0] * light + 20)}, ${Math.round(baseColor[1] * light + 30)}, ${Math.round(baseColor[2] * light + 30)})`;
      ctx.fill();
    }
  }

  // Shared mesh shape for OBJ and FBX: flat typed arrays, area-weighted
  // vertex normals, and a fit-to-unit-cube center/scale for the camera.
  // `welds` (optional) maps each vertex to the vertex whose normal it shares,
  // so per-polygon-vertex splits for UVs still shade smoothly.
  function finalizeMesh(positions, indices, faceCount, objectCount, welds = null, frameRanges = null) {
    const vertexCount = positions.length / 3;
    const ranges = frameRanges?.length ? frameRanges : [[0, positions.length]];
    let minX = Infinity, minY = Infinity, minZ = Infinity;
    let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
    for (const [start, end] of ranges) for (let i = start; i < end; i += 3) {
      const x = positions[i];
      const y = positions[i + 1];
      const z = positions[i + 2];
      if (x < minX) minX = x;
      if (y < minY) minY = y;
      if (z < minZ) minZ = z;
      if (x > maxX) maxX = x;
      if (y > maxY) maxY = y;
      if (z > maxZ) maxZ = z;
    }

    const frame = vertexCount ? modelFrame([minX, minY, minZ], [maxX, maxY, maxZ]) : { center: [0, 0, 0], scale: 2, fitRadius: 1 };
    // Empty box corners can make a rounded mesh look tiny. Measure once
    // from the same visible vertices that established the orbit center.
    const [cx, cy, cz] = frame.center;
    let maxSquared = 0;
    for (const [start, end] of ranges) for (let i = start; i < end; i += 3) {
      const x = positions[i] - cx, y = positions[i + 1] - cy, z = positions[i + 2] - cz;
      maxSquared = Math.max(maxSquared, x * x + y * y + z * z);
    }
    if (maxSquared > 0) frame.fitRadius = Math.sqrt(maxSquared) * frame.scale;

    const normals = new Float32Array(positions.length);
    const weld = welds ? (index) => welds[index] * 3 : (index) => index * 3;
    for (let t = 0; t < indices.length; t += 3) {
      const a = weld(indices[t]);
      const b = weld(indices[t + 1]);
      const c = weld(indices[t + 2]);
      const ux = positions[b] - positions[a];
      const uy = positions[b + 1] - positions[a + 1];
      const uz = positions[b + 2] - positions[a + 2];
      const vx = positions[c] - positions[a];
      const vy = positions[c + 1] - positions[a + 1];
      const vz = positions[c + 2] - positions[a + 2];
      const nx = uy * vz - uz * vy;
      const ny = uz * vx - ux * vz;
      const nz = ux * vy - uy * vx;
      for (const v of [a, b, c]) {
        normals[v] += nx;
        normals[v + 1] += ny;
        normals[v + 2] += nz;
      }
    }
    for (let i = 0; i < normals.length; i += 3) {
      const len = Math.hypot(normals[i], normals[i + 1], normals[i + 2]);
      if (len > 0) {
        normals[i] /= len;
        normals[i + 1] /= len;
        normals[i + 2] /= len;
      } else {
        normals[i + 2] = 1;
      }
    }
    if (welds) {
      for (let v = 0; v < vertexCount; v += 1) {
        const from = welds[v] * 3;
        if (from !== v * 3) normals.set(normals.subarray(from, from + 3), v * 3);
      }
    }

    return {
      positions,
      normals,
      indices,
      vertexCount,
      faceCount,
      triangleCount: indices.length / 3,
      objectCount,
      ...frame,
    };
  }

  function modelFrame(min, max) {
    const span = max.map((value, i) => value - min[i]);
    const size = Math.max(...span) || 1;
    return { min, max, center: min.map((value, i) => (value + max[i]) / 2), scale: 2 / size, fitRadius: Math.hypot(...span) / size };
  }

  function growFloat32(array, length) {
    if (length <= array.length) return array;
    const next = new Float32Array(Math.max(length, array.length * 2));
    next.set(array);
    return next;
  }

  function growUint32(array, length) {
    if (length <= array.length) return array;
    const next = new Uint32Array(Math.max(length, array.length * 2));
    next.set(array);
    return next;
  }

  // OBJ face corners have independent position/UV/normal indexes. Split at
  // UV and authored-normal seams; weld generated normals by source position.
  function parseObj(text) {
    const sourcePositions = [], sourceUvs = [], sourceNormals = [];
    let positions = new Float32Array(3 * 4096), uvs = new Float32Array(2 * 4096);
    let indices = new Uint32Array(3 * 8192);
    const corners = new Map(), weldByPosition = new Map(), welds = [], normals = [];
    const groups = [], cornerPositions = [], streamUv1 = [], streamTangents = [];
    let vertexCount = 0, indexCount = 0, faceCount = 0, objectCount = 0;
    let material = "", name = "", group = null, anyUvs = false;
    const resolve = (value, count) => {
      if (!/^-?\d+$/.test(value || "")) return -1;
      const raw = Number(value);
      const index = raw > 0 ? raw - 1 : count + raw;
      return raw && index >= 0 && index < count ? index : -1;
    };
    let start = 0;
    while (start < text.length) {
      let end = text.indexOf("\n", start);
      if (end < 0) end = text.length;
      const raw = text.slice(start, end);
      start = end + 1;
      // AnimeStudio appends the Mesh streams OBJ cannot carry as "#@name v..."
      // records in v-line order (tangents in the same mirrored space, w negated).
      if (raw.startsWith("#@uv1 ") || raw.startsWith("#@tangent ")) {
        const values = raw.slice(raw.indexOf(" ") + 1).trim().split(/\s+/).map(Number);
        if (raw[2] === "u") streamUv1.push(values[0] || 0, values[1] || 0);
        else streamTangents.push(values[0] || 0, values[1] || 0, values[2] || 0);
        continue;
      }
      const line = raw.split("#", 1)[0].trim();
      const match = line.match(/^(\S+)\s+(.*)$/);
      if (!match) continue;
      const [, command, value] = match;
      if (["v", "vt", "vn"].includes(command)) {
        const values = value.trim().split(/\s+/).map(Number);
        const width = command === "vt" ? 2 : 3;
        if (values.length >= width && values.slice(0, width).every(Number.isFinite)) {
          (command === "v" ? sourcePositions : command === "vt" ? sourceUvs : sourceNormals).push(values.slice(0, width));
        }
      } else if (command === "usemtl") {
        material = value.trim();
        group = null;
      } else if (command === "o" || command === "g") {
        name = value.trim();
        objectCount += 1;
        group = null;
      } else if (command === "f") {
        const face = value.trim().split(/\s+/).map((token) => {
          const parts = token.split("/");
          return [resolve(parts[0], sourcePositions.length), resolve(parts[1], sourceUvs.length), resolve(parts[2], sourceNormals.length)];
        });
        // Reject the entire invalid polygon rather than inventing a smaller one.
        if (face.length < 3 || face.some(([position]) => position < 0)) continue;
        if (!group) {
          group = { material, name, start: indexCount, count: 0, hasUvs: true };
          groups.push(group);
        }
        faceCount += 1;
        const vertices = face.map(([position, uv, normal]) => {
          if (uv < 0) group.hasUvs = false;
          const key = `${position}/${uv}/${normal}`;
          if (corners.has(key)) return corners.get(key);
          const index = vertexCount++;
          corners.set(key, index);
          positions = growFloat32(positions, vertexCount * 3);
          uvs = growFloat32(uvs, vertexCount * 2);
          positions.set(sourcePositions[position], index * 3);
          if (uv >= 0) { uvs.set(sourceUvs[uv], index * 2); anyUvs = true; }
          if (!weldByPosition.has(position)) weldByPosition.set(position, index);
          welds.push(weldByPosition.get(position));
          normals.push(normal >= 0 ? sourceNormals[normal] : null);
          cornerPositions.push(position);
          return index;
        });
        for (let i = 1; i + 1 < vertices.length; i += 1) {
          if (new Set([face[0][0], face[i][0], face[i + 1][0]]).size < 3) continue;
          indices = growUint32(indices, indexCount + 3);
          indices.set([vertices[0], vertices[i], vertices[i + 1]], indexCount);
          indexCount += 3;
          group.count += 3;
        }
      }
    }
    const mesh = finalizeMesh(positions.slice(0, vertexCount * 3), indices.slice(0, indexCount), faceCount, objectCount, welds);
    for (let index = 0; index < normals.length; index += 1) {
      const normal = normals[index];
      if (!normal) continue;
      const length = Math.hypot(...normal);
      if (length) mesh.normals.set(normal.map((value) => value / length), index * 3);
    }
    // Streams index source positions, so UV seams that split a corner keep them.
    const perCorner = (stream, width) => {
      if (stream.length !== sourcePositions.length * width || !sourcePositions.length) return null;
      const out = new Float32Array(vertexCount * width);
      cornerPositions.forEach((position, index) => {
        for (let j = 0; j < width; j += 1) out[index * width + j] = stream[position * width + j];
      });
      return out;
    };
    const uvs1 = perCorner(streamUv1, 2), tangents = perCorner(streamTangents, 3);
    for (const group of groups) group.hasUv1 = !!uvs1;
    return Object.assign(mesh, { sourceVertexCount: sourcePositions.length, uvs: anyUvs ? uvs.slice(0, vertexCount * 2) : null,
      uvs1, tangents, groups: groups.filter((group) => group.count) });
  }

  // Hidden/VLB_HGRP_SinglePass meshes are unit cones: xy on the unit circle,
  // z the square root of the fraction along the beam. Its vertex program
  // (DXBC) places them: z' = z^2, radius lerp(_ConeParams0.x, .y, z'),
  // xy tilted by _ConeParams1.xy / .z, length _DistanceFallOff.z.
  function placeVlbCone(model) {
    const vlb = (model.groups || []).map((group) => group.blend?.vlb).find(Boolean);
    if (!vlb || model.vlbPlaced) return;
    model.vlbPlaced = true;
    const [r0, r1] = vlb.cone;
    const length = vlb.fall[2] || 1;
    const [fx, fy, fz] = vlb.fwd;
    const positions = model.positions;
    let maxSquared = 0;
    const min = [Infinity, Infinity, Infinity];
    const max = [-Infinity, -Infinity, -Infinity];
    for (let i = 0; i < positions.length; i += 3) {
      const z = positions[i + 2] * positions[i + 2];
      const radius = r0 + (r1 - r0) * z;
      positions[i] = positions[i] * radius + (fz ? fx / fz : 0) * z * length;
      positions[i + 1] = positions[i + 1] * radius + (fz ? fy / fz : 0) * z * length;
      positions[i + 2] = z * length;
      for (let k = 0; k < 3; k += 1) {
        min[k] = Math.min(min[k], positions[i + k]);
        max[k] = Math.max(max[k], positions[i + k]);
      }
    }
    const frame = modelFrame(min, max);
    for (let i = 0; i < positions.length; i += 3) {
      const d = [0, 1, 2].map((k) => positions[i + k] - frame.center[k]);
      maxSquared = Math.max(maxSquared, d[0] * d[0] + d[1] * d[1] + d[2] * d[2]);
    }
    if (maxSquared > 0) frame.fitRadius = Math.sqrt(maxSquared) * frame.scale;
    Object.assign(model, frame);
  }

  // Name-linked materials are preview candidates, not renderer slot proof.
  // A single linked material can shade an exported Mesh OBJ; multiple
  // candidates require an explicit usemtl name, never guessed slot order.
  // A Mesh OBJ whose FBX Geometry connects its Materials publishes them by
  // submesh ("submeshMaterials"); group "<mesh>_<i>" holds submesh i's faces.
  function bindObjMaterials(model, relation, source = ASSET_STATE) {
    const linked = relation.materials || [];
    const names = [...new Set(linked.map((material) => material.name).filter(Boolean))];
    const submeshes = Array.isArray(relation.submeshMaterials) ? relation.submeshMaterials : null;
    // Groups exist only for faces, so the vertex-only "<mesh>" group is absent.
    const first = model.groups?.[0]?.name || "";
    const base = (model.groups || []).every((group) => group.name === first || group.name?.startsWith(`${first}_`))
      && !/_\d+$/.test(first) ? first : first.replace(/_\d+$/, "");
    for (const group of model.groups || []) {
      if (submeshes && !group.material) {
        const suffix = group.name === base ? "0" : group.name?.startsWith(`${base}_`) ? group.name.slice(base.length + 1) : "";
        const rel = /^\d+$/.test(suffix) ? submeshes[Number(suffix)] : null;
        const data = rel && source.relations?.[rel];
        if (data) {
          group.material = rel.match(/^Unity\/Material\/(.+)_p[0-9A-F]{16}\.json$/i)?.[1] || "";
          group.materialRel = rel;
          group.textureRel = materialBaseTextureRel(data);
          group.blend = data.blend || null;
          continue;
        }
      }
      if (!group.material && names.length === 1) group.material = names[0];
      const candidates = linked.filter((material) => material.name?.toLowerCase() === group.material.toLowerCase());
      if (candidates.length !== 1) continue;
      const data = source.relations[candidates[0].rel];
      if (!data) continue;
      group.textureRel = materialBaseTextureRel(data);
      group.blend = data.blend || null;
    }
  }

  // Stored Animator FBX name their same-name Materials exactly ("bound", from
  // the prefab bundle's preload table); other groups keep the name join.
  function bindFbxMaterials(model, relation, source = ASSET_STATE) {
    const byName = new Map();
    for (const rel of relation?.bound || []) {
      const name = rel.match(/^Unity\/Material\/(.+)_p[0-9A-F]{16}\.json$/i)?.[1]?.toLowerCase();
      if (!name) continue;
      byName.set(name, byName.has(name) && byName.get(name) !== rel ? null : rel);
    }
    const byId = materialRelByPathId(source);
    for (const group of model.groups || []) {
      delete group.materialRel;
      delete group.textureRel;
      delete group.blend;
      // An exported slot identity is exact and fails closed: an ambiguous or
      // unpublished Material leaves the group unbound instead of guessing.
      // The draw then skips every name-based fallback for the group
      // (exactMaterial): an unpublished Material has no texture or blend.
      const exact = group.materialId !== null && group.materialId !== undefined;
      group.exactMaterial = exact;
      const rel = exact
        ? (group.materialId && byId.get(group.materialId)) || null
        : byName.get(String(group.material || "").toLowerCase());
      const data = rel && source.relations?.[rel];
      if (exact) {
        group.materialRel = data ? rel : "";
        group.textureRel = (data && materialBaseTextureRel(data)) || "";
        group.blend = data?.blend || null;
        continue;
      }
      if (!data) continue;
      group.materialRel = rel;
      group.textureRel = materialBaseTextureRel(data);
      group.blend = data.blend || null;
    }
  }

  async function loadFbxAsset(rel) {
    await ensureAssetRelations();
    const cached = ASSET_STATE.fbxSummaryCache.get(rel);
    if (cached) return rememberCached(ASSET_STATE.fbxSummaryCache, rel, cached);

    const res = await fetch(assetHref(rel));
    if (!res.ok) throw new Error(`FBX HTTP ${res.status}`);
    const relation = ASSET_STATE.relations[rel];
    const blendFor = fbxBlendResolver(relation);
    const asset = await parseFbxAsset(await res.arrayBuffer(), {
      vlbFor: (name, id) => blendFor(name, id)?.vlb || null,
      decalFor: (name, id) => Boolean(blendFor(name, id)?.vfx2?.decal),
      fogFor: (name, id) => Boolean(blendFor(name, id)?.fvf),
    });
    if (asset.model) bindFbxMaterials(asset.model, ASSET_STATE.relations[rel]);
    return rememberCached(ASSET_STATE.fbxSummaryCache, rel, asset);
  }

  // The published blend a stored FBX material slot resolves to: the exact
  // Material object its renderer slot holds when the export records one,
  // else its bound same-name Material, else the name join the draw uses.
  function fbxBlendResolver(relation, source = ASSET_STATE) {
    const bound = new Map();
    for (const rel of relation?.bound || []) {
      const name = rel.match(/^Unity\/Material\/(.+)_p[0-9A-F]{16}\.json$/i)?.[1]?.toLowerCase();
      if (name) bound.set(name, source.relations?.[rel]?.blend || null);
    }
    const blends = materialBlendIndex(source);
    const byId = materialRelByPathId(source);
    return (name, id = null) => {
      if (id !== null) return (id && source.relations?.[byId.get(id)]?.blend) || null;
      const key = String(name || "").toLowerCase();
      return (bound.has(key) ? bound.get(key) : blends.get(key)) || null;
    };
  }

  // Hidden/VLB_HGRP_SinglePass cone placement (see placeVlbCone) of one
  // unit-cone vertex, written to out[0..2].
  function vlbConeVertex(vlb, x, y, z, out) {
    const [r0, r1] = vlb.cone;
    const length = vlb.fall[2] || 1;
    const [fx, fy, fz] = vlb.fwd;
    const t = z * z;
    const radius = r0 + (r1 - r0) * t;
    out[0] = x * radius + (fz ? fx / fz : 0) * t * length;
    out[1] = y * radius + (fz ? fy / fz : 0) * t * length;
    out[2] = t * length;
  }

  async function parseFbxAsset(buffer, { vlbFor = null, decalFor = null, fogFor = null } = {}) {
    const bytes = new Uint8Array(buffer);
    const header = new TextDecoder("ascii").decode(bytes.subarray(0, Math.min(bytes.length, 21)));
    let asset;
    if (header.startsWith("Kaydara FBX Binary")) {
      const tree = parseBinaryFbxTree(buffer);
      asset = { summary: summarizeFbxTree(tree), model: null, geometryError: "" };
      try {
        asset.model = await buildFbxMesh(tree, buffer, { vlbFor, decalFor, fogFor });
      } catch (error) {
        asset.geometryError = String(error?.message || error);
      }
    } else {
      const text = new TextDecoder("utf-8").decode(bytes.subarray(0, Math.min(bytes.length, 512000)));
      asset = { summary: parseAsciiFbxSummary(text), model: null, geometryError: "" };
    }
    return asset;
  }

  function parseAsciiFbxSummary(text) {
    const summary = {
      format: "ASCII",
      version: 0,
      nodeCount: 0,
      counts: {},
      sampleNames: [],
    };

    const versionMatch = text.match(/FBXVersion:\s*(\d+)/);
    if (versionMatch) summary.version = Number(versionMatch[1]) || 0;

    const sampleSet = new Set();
    const nodeRe = /^\s*([A-Za-z][A-Za-z0-9_]+)\s*:/gm;
    let match;
    while ((match = nodeRe.exec(text))) {
      const name = match[1];
      summary.nodeCount += 1;
      summary.counts[name] = (summary.counts[name] || 0) + 1;
    }

    const sampleRe = /^\s*(Model|Geometry|Material|Texture|AnimationStack)\s*:\s*"([^"]+)"/gm;
    while ((match = sampleRe.exec(text)) && summary.sampleNames.length < 6) {
      const cleaned = cleanFbxSampleName(match[2]);
      if (!cleaned || sampleSet.has(cleaned)) continue;
      sampleSet.add(cleaned);
      summary.sampleNames.push(cleaned);
    }

    return summary;
  }

  // Binary FBX node tree. Scalar properties are decoded in place (64-bit
  // integers as decimal strings, so object ids stay exact); array properties
  // stay lazy descriptors that decodeFbxArray inflates on demand.
  function parseBinaryFbxTree(buffer) {
    const bytes = new Uint8Array(buffer);
    const view = new DataView(buffer);
    const decoder = new TextDecoder("utf-8");
    const version = bytes.length >= 27 ? view.getUint32(23, true) : 0;
    const is64 = version >= 7500;
    const wordSize = is64 ? 8 : 4;
    const nullRecordLen = is64 ? 25 : 13;
    const tree = { format: "Binary", version, nodes: [], complete: true };

    const readWord = (offset) => (is64 ? Number(view.getBigUint64(offset, true)) : view.getUint32(offset, true));

    function isNullRecord(offset) {
      if (offset + nullRecordLen > bytes.length) return false;
      for (let index = 0; index < nullRecordLen; index += 1) {
        if (bytes[offset + index] !== 0) return false;
      }
      return true;
    }

    function readProperty(offset) {
      const type = String.fromCharCode(bytes[offset]);
      const cursor = offset + 1;
      switch (type) {
        case "Y": return [view.getInt16(cursor, true), cursor + 2];
        case "C": return [bytes[cursor] !== 0, cursor + 1];
        case "I": return [view.getInt32(cursor, true), cursor + 4];
        case "F": return [view.getFloat32(cursor, true), cursor + 4];
        case "D": return [view.getFloat64(cursor, true), cursor + 8];
        case "L": return [view.getBigInt64(cursor, true).toString(), cursor + 8];
        case "R": return [null, cursor + 4 + view.getUint32(cursor, true)];
        case "S": {
          const length = view.getUint32(cursor, true);
          const end = Math.min(bytes.length, cursor + 4 + length);
          return [decoder.decode(bytes.subarray(cursor + 4, end)), cursor + 4 + length];
        }
        case "b":
        case "c":
        case "d":
        case "f":
        case "i":
        case "l": {
          const descriptor = {
            arrayType: type,
            length: view.getUint32(cursor, true),
            encoding: view.getUint32(cursor + 4, true),
            byteLength: view.getUint32(cursor + 8, true),
            offset: cursor + 12,
          };
          return [descriptor, descriptor.offset + descriptor.byteLength];
        }
        default:
          throw new Error(`Unsupported FBX property type: ${type}`);
      }
    }

    function parseNode(offset) {
      const endOffset = readWord(offset);
      const propertyCount = readWord(offset + wordSize);
      const propertyListLen = readWord(offset + wordSize * 2);
      let cursor = offset + wordSize * 3;
      const nameLen = bytes[cursor];
      cursor += 1;
      if (!endOffset || endOffset <= offset || endOffset > bytes.length) {
        throw new Error(`FBX node at ${offset} has invalid end offset ${endOffset}`);
      }
      const node = {
        name: decoder.decode(bytes.subarray(cursor, cursor + nameLen)),
        props: [],
        children: [],
      };
      cursor += nameLen;

      const propEnd = cursor + propertyListLen;
      for (let index = 0; index < propertyCount && cursor < propEnd; index += 1) {
        const [value, next] = readProperty(cursor);
        node.props.push(value);
        cursor = next;
      }
      cursor = propEnd;

      while (cursor + nullRecordLen <= endOffset) {
        if (isNullRecord(cursor)) {
          cursor += nullRecordLen;
          break;
        }
        const child = parseNode(cursor);
        node.children.push(child.node);
        cursor = child.nextOffset;
      }
      return { node, nextOffset: endOffset };
    }

    try {
      let cursor = 27;
      while (cursor + nullRecordLen <= bytes.length && !isNullRecord(cursor)) {
        const { node, nextOffset } = parseNode(cursor);
        tree.nodes.push(node);
        cursor = nextOffset;
      }
    } catch (error) {
      if (!tree.nodes.length) throw error;
      tree.complete = false;
    }
    return tree;
  }

  function summarizeFbxTree(tree) {
    const summary = {
      format: tree.format,
      version: tree.version,
      nodeCount: 0,
      counts: {},
      sampleNames: [],
    };
    const sampleSet = new Set();
    const sampleKinds = new Set(["Model", "Geometry", "Material", "Texture", "AnimationStack"]);
    const stack = [...tree.nodes];
    while (stack.length) {
      const node = stack.pop();
      summary.nodeCount += 1;
      summary.counts[node.name] = (summary.counts[node.name] || 0) + 1;
      if (sampleKinds.has(node.name) && summary.sampleNames.length < 6) {
        for (const value of node.props) {
          if (typeof value !== "string") continue;
          const cleaned = cleanFbxSampleName(value);
          if (!cleaned || /^-?\d+$/.test(cleaned) || sampleSet.has(cleaned)) continue;
          sampleSet.add(cleaned);
          summary.sampleNames.push(cleaned);
          break;
        }
      }
      stack.push(...node.children);
    }
    return summary;
  }

  async function inflateZlib(data) {
    if (typeof DecompressionStream !== "function") {
      throw new Error("compressed FBX arrays need DecompressionStream");
    }
    const stream = new Blob([data]).stream().pipeThrough(new DecompressionStream("deflate"));
    return new Uint8Array(await new Response(stream).arrayBuffer());
  }

  async function decodeFbxArray(buffer, descriptor) {
    if (!descriptor || typeof descriptor !== "object" || !descriptor.arrayType) return null;
    const raw = new Uint8Array(buffer, descriptor.offset, descriptor.byteLength);
    let data;
    if (descriptor.encoding === 0) data = raw.slice();
    else if (descriptor.encoding === 1) data = await inflateZlib(raw);
    else throw new Error(`Unsupported FBX array encoding ${descriptor.encoding}`);

    const out = data.buffer;
    switch (descriptor.arrayType) {
      case "d": return new Float64Array(out, 0, descriptor.length);
      case "f": return new Float32Array(out, 0, descriptor.length);
      case "i": return new Int32Array(out, 0, descriptor.length);
      case "l": return Float64Array.from(new BigInt64Array(out, 0, descriptor.length), Number);
      default: return new Uint8Array(out, 0, descriptor.length);
    }
  }

  function fbxChild(node, name) {
    return node?.children.find((child) => child.name === name) || null;
  }

  // Properties70 P records: [name, type, label, flags, ...values].
  function fbxProperties70(node) {
    const props = new Map();
    for (const record of fbxChild(node, "Properties70")?.children || []) {
      if (record.name === "P" && typeof record.props[0] === "string") {
        props.set(record.props[0], record.props.slice(4));
      }
    }
    return props;
  }

  // AnimeStudio writes the user string HGMaterialSlots on each mesh Model:
  // one "<serialized file>:<path id>\t<material name>" line per connected
  // Material, naming the Unity Material object the renderer slot holds.
  // Returns material name -> unsigned 16-hex PathID, "" when the name stands
  // for several Material objects on that renderer; an older export without
  // the property gives an empty map.
  function fbxMaterialSlots(model) {
    const slots = new Map();
    const text = fbxProperties70(model).get("HGMaterialSlots")?.[0];
    if (typeof text !== "string") return slots;
    for (const line of text.split("\n")) {
      const tab = line.indexOf("\t");
      if (tab < 0) continue;
      const name = line.slice(tab + 1);
      const pathId = line.slice(line.lastIndexOf(":", tab) + 1, tab);
      const hex = /^-?\d+$/.test(pathId)
        ? BigInt.asUintN(64, BigInt(pathId)).toString(16).toUpperCase().padStart(16, "0") : "";
      slots.set(name, slots.has(name) && slots.get(name) !== hex ? "" : hex);
    }
    return slots;
  }

  function mat4Multiply(a, b) {
    const out = new Float64Array(16);
    for (let col = 0; col < 4; col += 1) {
      for (let row = 0; row < 4; row += 1) {
        out[col * 4 + row] =
          a[row] * b[col * 4] + a[4 + row] * b[col * 4 + 1] + a[8 + row] * b[col * 4 + 2] + a[12 + row] * b[col * 4 + 3];
      }
    }
    return out;
  }

  // General 4x4 inverse (column-major); null when singular.
  function mat4Invert(m) {
    const [a00, a01, a02, a03, a10, a11, a12, a13, a20, a21, a22, a23, a30, a31, a32, a33] = m;
    const b00 = a00 * a11 - a01 * a10, b01 = a00 * a12 - a02 * a10, b02 = a00 * a13 - a03 * a10;
    const b03 = a01 * a12 - a02 * a11, b04 = a01 * a13 - a03 * a11, b05 = a02 * a13 - a03 * a12;
    const b06 = a20 * a31 - a21 * a30, b07 = a20 * a32 - a22 * a30, b08 = a20 * a33 - a23 * a30;
    const b09 = a21 * a32 - a22 * a31, b10 = a21 * a33 - a23 * a31, b11 = a22 * a33 - a23 * a32;
    const det = b00 * b11 - b01 * b10 + b02 * b09 + b03 * b08 - b04 * b07 + b05 * b06;
    if (!det || !Number.isFinite(det)) return null;
    const d = 1 / det;
    return Float64Array.from([
      (a11 * b11 - a12 * b10 + a13 * b09) * d, (a02 * b10 - a01 * b11 - a03 * b09) * d,
      (a31 * b05 - a32 * b04 + a33 * b03) * d, (a22 * b04 - a21 * b05 - a23 * b03) * d,
      (a12 * b08 - a10 * b11 - a13 * b07) * d, (a00 * b11 - a02 * b08 + a03 * b07) * d,
      (a32 * b02 - a30 * b05 - a33 * b01) * d, (a20 * b05 - a22 * b02 + a23 * b01) * d,
      (a10 * b10 - a11 * b08 + a13 * b06) * d, (a01 * b08 - a00 * b10 - a03 * b06) * d,
      (a30 * b04 - a31 * b02 + a33 * b00) * d, (a21 * b02 - a20 * b04 - a23 * b00) * d,
      (a11 * b07 - a10 * b09 - a12 * b06) * d, (a00 * b09 - a01 * b07 + a02 * b06) * d,
      (a31 * b01 - a30 * b03 - a32 * b00) * d, (a20 * b03 - a21 * b01 + a22 * b00) * d,
    ]);
  }

  // HGRP/Effect/VFXFakeVolumeFog marches the unit cube of its renderer's
  // object space. The returned matrix maps model space to that cube
  // (mesh bounds normalised to -0.5..0.5, so a non-unit box still fits).
  function fbxFogBox(vertices, matrix) {
    const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
    for (let i = 0; i + 2 < vertices.length; i += 3) {
      for (let k = 0; k < 3; k += 1) {
        min[k] = Math.min(min[k], vertices[i + k]);
        max[k] = Math.max(max[k], vertices[i + k]);
      }
    }
    if (!(max[0] > min[0] && max[1] > min[1] && max[2] > min[2])) return null;
    const unit = new Float64Array(16);
    for (let k = 0; k < 3; k += 1) {
      unit[k * 5] = 1 / (max[k] - min[k]);
      unit[12 + k] = -(min[k] + max[k]) / 2 / (max[k] - min[k]);
    }
    unit[15] = 1;
    const inverse = matrix ? mat4Invert(matrix) : null;
    if (matrix && !inverse) return null;
    return Float32Array.from(inverse ? mat4Multiply(unit, inverse) : unit);
  }

  // T * R * S with FBX's default XYZ Euler order (R = Rz * Ry * Rx).
  function mat4FromFbxTransform(translation, rotationDeg, scaling) {
    const [rx, ry, rz] = rotationDeg.map((deg) => (deg * Math.PI) / 180);
    const cx = Math.cos(rx), sx = Math.sin(rx);
    const cy = Math.cos(ry), sy = Math.sin(ry);
    const cz = Math.cos(rz), sz = Math.sin(rz);
    const r = [
      cy * cz, cy * sz, -sy,
      sx * sy * cz - cx * sz, sx * sy * sz + cx * cz, sx * cy,
      cx * sy * cz + sx * sz, cx * sy * sz - sx * cz, cx * cy,
    ];
    const m = new Float64Array(16);
    for (let col = 0; col < 3; col += 1) {
      m[col * 4] = r[col * 3] * scaling[col];
      m[col * 4 + 1] = r[col * 3 + 1] * scaling[col];
      m[col * 4 + 2] = r[col * 3 + 2] * scaling[col];
    }
    m[12] = translation[0];
    m[13] = translation[1];
    m[14] = translation[2];
    m[15] = 1;
    return m;
  }

  function fbxVector(props, name, fallback) {
    const value = props.get(name);
    if (!value || value.length < 3) return fallback;
    const vector = value.slice(0, 3).map(Number);
    return vector.every(Number.isFinite) ? vector : fallback;
  }

  function fbxModelLocalMatrix(model) {
    const props = fbxProperties70(model);
    const preRotation = fbxVector(props, "PreRotation", [0, 0, 0]);
    const local = mat4Multiply(
      mat4FromFbxTransform(fbxVector(props, "Lcl Translation", [0, 0, 0]), preRotation, [1, 1, 1]),
      mat4FromFbxTransform([0, 0, 0], fbxVector(props, "Lcl Rotation", [0, 0, 0]), fbxVector(props, "Lcl Scaling", [1, 1, 1])),
    );
    const geometric = mat4FromFbxTransform(
      fbxVector(props, "GeometricTranslation", [0, 0, 0]),
      fbxVector(props, "GeometricRotation", [0, 0, 0]),
      fbxVector(props, "GeometricScaling", [1, 1, 1]),
    );
    return { local, geometric };
  }

  // LayerElement* reader: values are addressed by polygon-vertex or by control
  // point (MappingInformationType), optionally through an index array.
  async function decodeFbxLayer(buffer, layer, valueName, indexName, width = 2, pointCount = 0, cornerCount = 0) {
    if (!layer) return null;
    const values = await decodeFbxArray(buffer, fbxChild(layer, valueName)?.props[0]);
    if (!values?.length || values.length % width) return null;
    const reference = String(fbxChild(layer, "ReferenceInformationType")?.props[0] || "");
    const index = reference === "Direct" ? null : await decodeFbxArray(buffer, fbxChild(layer, indexName)?.props[0]);
    if (reference.startsWith("Index") && !index) return null;
    const mapping = String(fbxChild(layer, "MappingInformationType")?.props[0] || "");
    const byPolygonVertex = mapping === "ByPolygonVertex";
    if (!byPolygonVertex && !["ByVertice", "ByVertex", "ByControlPoint"].includes(mapping)) return null;
    const count = byPolygonVertex ? cornerCount : pointCount;
    if (index ? index.length < count || index.some(i => i < 0 || i >= values.length / width)
              : values.length < count * width) return null;
    return { values, index, byPolygonVertex };
  }

  function fbxLayerIndex(layer, pv, cp) {
    const at = layer.byPolygonVertex ? pv : cp;
    return layer.index ? layer.index[at] : at;
  }

  // A tangent follows the linear part of the point transform. A normal
  // follows its cofactor, preserving the transformed face winding even on
  // reflected instances. Ignore translations and fall back on singular data.
  function writeFbxDirection(dst, out, layer, pv, cp, matrix, offset, normal) {
    const i = fbxLayerIndex(layer, pv, cp) * 3;
    const x = layer.values[i], y = layer.values[i + 1], z = layer.values[i + 2];
    let dx = x, dy = y, dz = z;
    if (matrix) {
      const a = matrix[offset], b = matrix[offset + 4], c = matrix[offset + 8];
      const d = matrix[offset + 1], e = matrix[offset + 5], f = matrix[offset + 9];
      const g = matrix[offset + 2], h = matrix[offset + 6], k = matrix[offset + 10];
      if (normal) {
        // Cofactor matrix = det * inverse-transpose; a mirrored (negative
        // determinant) node would otherwise point every normal inward.
        const s = a*(e*k-f*h) - b*(d*k-f*g) + c*(d*h-e*g) < 0 ? -1 : 1;
        dx = s * ((e*k-f*h)*x + (f*g-d*k)*y + (d*h-e*g)*z);
        dy = s * ((c*h-b*k)*x + (a*k-c*g)*y + (b*g-a*h)*z);
        dz = s * ((b*f-c*e)*x + (c*d-a*f)*y + (a*e-b*d)*z);
      } else {
        dx = a*x + b*y + c*z;
        dy = d*x + e*y + f*z;
        dz = g*x + h*y + k*z;
      }
    }
    const length = Math.hypot(dx, dy, dz);
    if (!Number.isFinite(length) || length < 1e-15) return;
    dst[out] = dx / length;
    dst[out + 1] = dy / length;
    dst[out + 2] = dz / length;
  }

  function isFbxShadowName(name) {
    if (/shadow_?proxy|eyes?[_\s-]?shadow|hair[_\s-]?shadow/i.test(name)) return true;
    // `hs` abbreviates character hair-shadow meshes, but also occurs in
    // ordinary machine/region names. Require character context or an actual
    // terminal HS label; `hs_machine` must not hide a mechanical surface.
    return /(?:^|[_\s-])hs(?:[_\s\d-]|$)/i.test(name)
      && (/(?:^|[_\s-])(?:actor|npc|chr|character)(?:[_\s\d-]|$)/i.test(name)
        || /(?:^|[_\s-])hs(?:[_\s-]*\d+)?(?:[_-]lod\d+)?$/i.test(name));
  }

  // Shadow proxies (`*_shadowProxyDesktop`, ShadowsOnly in the prefab) never
  // draw colour; hair/eye/eye-white shadow meshes are overlay decals.
  function fbxShadowKind(name) {
    return /shadow_?proxy/i.test(name) ? "shadow" : "overlay";
  }

  // Bakes every Geometry "Mesh" into one indexed mesh in scene space, using
  // connected skin clusters for the stored skeleton pose, or its Model chain
  // for a rigid mesh. Vertices are emitted per polygon-vertex so UVs survive;
  // triangles use the owner Model's connected material slots.
  async function buildFbxMesh(tree, buffer, { vlbFor = null, decalFor = null, fogFor = null } = {}) {
    const objects = tree.nodes.find((node) => node.name === "Objects");
    if (!objects) return null;
    const connections = tree.nodes.find((node) => node.name === "Connections");

    const models = new Map();
    const deformers = new Map();
    const materialNames = new Map();
    const geometries = [];
    for (const node of objects.children) {
      if (node.name === "Model") models.set(node.props[0], node);
      else if (node.name === "Deformer") deformers.set(node.props[0], node);
      else if (node.name === "Material") materialNames.set(node.props[0], String(node.props[1] || "").split("\u0000\u0001")[0]);
      else if (node.name === "Geometry" && node.props[2] === "Mesh") geometries.push(node);
    }

    const parentsOf = new Map();
    const childrenOf = new Map();
    const modelMaterials = new Map();
    for (const record of connections?.children || []) {
      if (record.name !== "C" || record.props[0] !== "OO") continue;
      const [, child, parent] = record.props;
      if (!parentsOf.has(child)) parentsOf.set(child, []);
      parentsOf.get(child).push(parent);
      if (!childrenOf.has(parent)) childrenOf.set(parent, []);
      childrenOf.get(parent).push(child);
      if (materialNames.has(child)) {
        if (!modelMaterials.has(parent)) modelMaterials.set(parent, []);
        modelMaterials.get(parent).push(materialNames.get(child));
      }
    }

    const worldCache = new Map();
    const worldMatrix = (id, depth = 0) => {
      if (worldCache.has(id)) return worldCache.get(id);
      const model = models.get(id);
      const { local } = fbxModelLocalMatrix(model);
      const parent = (parentsOf.get(id) || []).find((candidate) => models.has(candidate));
      const world = parent && depth < 256 ? mat4Multiply(worldMatrix(parent, depth + 1), local) : local;
      worldCache.set(id, world);
      return world;
    };

    const skinClusters = async (geometryId, vertexCount) => {
      const clusters = [];
      for (const skinId of childrenOf.get(geometryId) || []) {
        const skin = deformers.get(skinId);
        if (skin?.props[2] !== "Skin") continue;
        const skinningType = fbxChild(skin, "SkinningType")?.props[0];
        if (skinningType !== undefined && ![0, 1, "Rigid", "Linear"].includes(skinningType)) {
          throw new Error(`Unsupported FBX skinning type: ${skinningType}`);
        }
        for (const clusterId of childrenOf.get(skinId) || []) {
          const cluster = deformers.get(clusterId);
          if (cluster?.props[2] !== "Cluster") continue;
          const indexes = await decodeFbxArray(buffer, fbxChild(cluster, "Indexes")?.props[0]);
          const weights = await decodeFbxArray(buffer, fbxChild(cluster, "Weights")?.props[0]);
          if (!indexes?.length && !weights?.length) continue;
          const bone = (childrenOf.get(clusterId) || []).find((id) => models.has(id));
          let bind = await decodeFbxArray(buffer, fbxChild(cluster, "Transform")?.props[0]);
          const mode = String(fbxChild(cluster, "Mode")?.props[0] || "Normalize");
          if (!indexes || !weights || indexes.length !== weights.length || !bone || bind?.length !== 16) {
            throw new Error(`Invalid FBX skin cluster: ${clusterId}`);
          }
          // A bone bound under a zero-scale parent has a singular retail
          // bindpose, which the exporter writes as NaN. Unity skins those
          // vertices to NaN, so they draw nothing; collapse them to the bone
          // origin with a zero bind instead of rejecting the whole model.
          if (!Array.from(bind).every(Number.isFinite)) bind = new Float64Array(16);
          if (!["Normalize", "Total1"].includes(mode)) throw new Error(`Unsupported FBX cluster mode: ${mode}`);
          for (let i = 0; i < indexes.length; i += 1) {
            if (!Number.isInteger(indexes[i]) || indexes[i] < 0 || indexes[i] >= vertexCount
              || !Number.isFinite(weights[i]) || weights[i] < 0) {
              throw new Error(`Invalid FBX skin influence: ${clusterId} at ${i}`);
            }
          }
          // The binary cluster's Transform is already mesh-to-bind-bone
          // (inverse(TransformLink) * meshBind), unlike the SDK getter's
          // meshBind matrix. Apply the current bone world matrix directly;
          // applying the mesh world matrix again would double its placement.
          clusters.push({ indexes, weights, mode, bone, bind, matrix: mat4Multiply(worldMatrix(bone), bind) });
        }
      }
      if (new Set(clusters.map((cluster) => cluster.mode)).size > 1) throw new Error("Mixed FBX cluster modes");
      return clusters;
    };

    const skinVertices = (vertices, clusters, meshWorld, geometric, hasDirections) => {
      if (!clusters.length) return null;
      const posed = new Float64Array(vertices.length);
      const weightSums = new Float64Array(vertices.length / 3);
      // Keep the same column stride as the rigid transform. Each corner
      // uses its own authored direction with the control point's weights.
      const frames = hasDirections ? new Float32Array(weightSums.length * 12) : null;
      for (const { indexes, weights, matrix } of clusters) {
        const m = mat4Multiply(matrix, geometric);
        for (let i = 0; i < indexes.length; i += 1) {
          const cp = indexes[i], at = cp * 3, weight = weights[i];
          const x = vertices[at], y = vertices[at + 1], z = vertices[at + 2];
          posed[at] += weight * (m[0] * x + m[4] * y + m[8] * z + m[12]);
          posed[at + 1] += weight * (m[1] * x + m[5] * y + m[9] * z + m[13]);
          posed[at + 2] += weight * (m[2] * x + m[6] * y + m[10] * z + m[14]);
          weightSums[cp] += weight;
          if (frames) {
            for (let j = 0; j < 12; j++) frames[cp * 12 + j] += weight * m[j];
          }
        }
      }
      for (let cp = 0; cp < weightSums.length; cp += 1) {
        const at = cp * 3, sum = weightSums[cp];
        if (sum > 0 && clusters[0].mode === "Normalize") {
          posed[at] /= sum; posed[at + 1] /= sum; posed[at + 2] /= sum;
        } else {
          // Total1 retains the uninfluenced fraction; an unweighted control
          // point in either mode keeps its ordinary mesh placement.
          const rest = sum > 0 ? 1 - sum : 1;
          const x = vertices[at], y = vertices[at + 1], z = vertices[at + 2], m = meshWorld;
          posed[at] += rest * (m[0] * x + m[4] * y + m[8] * z + m[12]);
          posed[at + 1] += rest * (m[1] * x + m[5] * y + m[9] * z + m[13]);
          posed[at + 2] += rest * (m[2] * x + m[6] * y + m[10] * z + m[14]);
          if (frames) {
            for (let j = 0; j < 12; j++) frames[cp * 12 + j] += rest * m[j];
          }
        }
      }
      // The common positive Normalize divisor cancels on unit directions.
      return { posed, frames };
    };

    // Prefabs carry every LOD and an untransformed shadow proxy beside the
    // render meshes; the viewer shows one LOD at a time and starts with the
    // shadow proxies off so copies do not overlap.
    const modelName = (id) => String(models.get(id)?.props[1] || "").split("\u0000\u0001")[0];
    const lodOf = (id) => {
      for (let current = id, depth = 0; current && depth < 256; depth += 1) {
        const match = modelName(current).match(/(?:^|[_-])lod(\d+)$/i);
        if (match) return Number(match[1]);
        current = (parentsOf.get(current) || []).find((candidate) => models.has(candidate));
      }
      return null;
    };
    const lodFamilyOf = (id) => {
      const chain = [];
      for (let current = id, depth = 0; current && depth < 256; depth += 1) {
        chain.unshift({ id: current, name: modelName(current) });
        current = (parentsOf.get(current) || []).find((candidate) => models.has(candidate));
      }
      const pattern = /(?:^|[_-])lod\d+$/i;
      const first = chain.findIndex((node) => pattern.test(node.name));
      if (first < 0) return null;
      // Keep the owning branch's identity: same-name sibling instances may
      // have different available LODs and must not suppress one another.
      return JSON.stringify([first ? chain[first - 1].id : 0,
        ...chain.slice(first).map((node) => node.name.replace(pattern, "_lod#").toLowerCase())]);
    };
    const shadowPartKind = (id) => {
      for (let current = id, depth = 0; current && depth < 256; depth += 1) {
        const name = modelName(current);
        if (isFbxShadowName(name)) return fbxShadowKind(name);
        current = (parentsOf.get(current) || []).find((candidate) => models.has(candidate));
      }
      return null;
    };

    const parts = [];
    let totalVertices = 0;
    let faceCount = 0;
    let hasUvs = false;
    for (const geometry of geometries) {
      const vertices = await decodeFbxArray(buffer, fbxChild(geometry, "Vertices")?.props[0]);
      const polygonIndex = await decodeFbxArray(buffer, fbxChild(geometry, "PolygonVertexIndex")?.props[0]);
      if (!vertices || !polygonIndex || vertices.length < 9) continue;
      const vertexCount = Math.floor(vertices.length / 3);
      const layer = (node, name, index, width) =>
        decodeFbxLayer(buffer, node, name, index, width, vertexCount, polygonIndex.length);
      const uv = await layer(fbxChild(geometry, "LayerElementUV"), "UV", "UVIndex", 2);
      // AnimeStudio labels the second UV set UV1 but writes it as the
      // normal-map layer. The slot name alone does not select that UV set.
      const secondUv = geometry.children.find(child =>
        (child.name === "LayerElementNormalMapUV" || child.name === "LayerElementUV") &&
        fbxChild(child, "Name")?.props[0] === "UV1");
      const uv1 = await layer(secondUv, "UV", "UVIndex", 2);
      const normal = await layer(fbxChild(geometry, "LayerElementNormal"), "Normals", "NormalsIndex", 3);
      const tangent = uv && normal && await layer(fbxChild(geometry, "LayerElementTangent"), "Tangents", "TangentsIndex", 3);
      const materialLayer = fbxChild(geometry, "LayerElementMaterial");
      const polygonMaterials = await decodeFbxArray(buffer, fbxChild(materialLayer, "Materials")?.props[0]);
      const allSameMaterial = String(fbxChild(materialLayer, "MappingInformationType")?.props[0] || "") === "AllSame";
      const controlPoint = (pv) => (polygonIndex[pv] < 0 ? ~polygonIndex[pv] : polygonIndex[pv]);

      // Triangles as polygon-vertex indices, with each triangle's material slot.
      const triangles = [];
      const triangleSlots = [];
      let polygonStart = 0;
      let polygon = 0;
      for (let i = 0; i < polygonIndex.length; i += 1) {
        if (polygonIndex[i] >= 0) continue;
        faceCount += 1;
        const slot = polygonMaterials ? polygonMaterials[allSameMaterial ? 0 : polygon] || 0 : 0;
        const first = controlPoint(polygonStart);
        for (let k = polygonStart + 1; k + 1 <= i; k += 1) {
          const b = controlPoint(k);
          const c = controlPoint(k + 1);
          if (first === b || b === c || first === c) continue;
          if (first >= vertexCount || b >= vertexCount || c >= vertexCount) continue;
          triangles.push(polygonStart, k, k + 1);
          triangleSlots.push(slot);
        }
        polygonStart = i + 1;
        polygon += 1;
      }
      if (!triangles.length) continue;
      if (uv) hasUvs = true;

      // Every mesh object is kept so the viewer can toggle it; only the
      // lowest LOD outside the shadow proxy starts visible.
      const owners = (parentsOf.get(geometry.props[0]) || []).filter((id) => models.has(id));
      const clusters = await skinClusters(geometry.props[0], vertexCount);
      const placements = owners.length
        ? owners.map((id) => {
          const { geometric } = fbxModelLocalMatrix(models.get(id));
          return {
            object: id,
            transform: mat4Multiply(worldMatrix(id), geometric),
            geometric,
            materials: modelMaterials.get(id) || [],
          };
        })
        : [{ object: geometry.props[0], transform: null, materials: [] }];
      for (const { object, transform, geometric, materials } of placements) {
        const skin = transform ? skinVertices(vertices, clusters, transform, geometric, Boolean(normal)) : null;
        // Unity flips the winding of negatively scaled renderers.
        const m = transform;
        const mirrored = Boolean(m) && m[0] * (m[5] * m[10] - m[9] * m[6]) - m[4] * (m[1] * m[10] - m[9] * m[2])
          + m[8] * (m[1] * m[6] - m[5] * m[2]) < 0;
        parts.push({ object, vertices: skin?.posed || vertices, polygonIndex, controlPoint, uv, uv1, normal, tangent,
          frames: skin?.frames, triangles, triangleSlots, transform: skin ? null : transform, materials, mirrored,
          raw: vertices, clusters, geometric, owner: transform ? object : null });
        totalVertices += polygonIndex.length;
      }
    }
    if (!parts.length) return null;

    const meshObjects = [];
    const shadowsOnlyModel = (object) => Number(fbxProperties70(models.get(object)).get("HGShadowsOnly")?.[0]) === 1;
    const objectIndex = new Map();
    for (const { object } of parts) {
      if (objectIndex.has(object)) continue;
      objectIndex.set(object, meshObjects.length);
      meshObjects.push({
        id: object,
        name: models.has(object) ? modelName(object) : "Mesh",
        lod: models.has(object) ? lodOf(object) : null,
        lodFamily: models.has(object) ? lodFamilyOf(object) : null,
        // The exporter marks a renderer whose cast mode is ShadowsOnly with the
        // user property HGShadowsOnly; it draws no colour in retail, like a
        // shadow proxy, whatever its material is called.
        kind: models.has(object) ? (shadowsOnlyModel(object) ? "shadow" : shadowPartKind(object)) : null,
        // The exporter writes Visibility 0 on a renderer the saved prefab does
        // not draw (disabled, or below an inactive GameObject).
        prefabHidden: models.has(object) && !shadowsOnlyModel(object)
          && Number(fbxProperties70(models.get(object)).get("Visibility")?.[0]) === 0,
        materials: new Set(),
        materialSlots: models.has(object) ? fbxMaterialSlots(models.get(object)) : new Map(),
      });
    }
    for (const { object, materials } of parts) {
      for (const material of materials) meshObjects[objectIndex.get(object)].materials.add(material);
    }
    // Effect parts (fx meshes or fx materials) start hidden like shadow proxies,
    // unless the prefab is nothing but effects. Hair/eye shadow decals are
    // drawn (as stencilled multiply overlays); shadow proxies are caster-only.
    const vfxPattern = /(?:^|[_\s-])v?fx(?:part)?(?:[_\s\d-]|$)|effect/i;
    for (const object of meshObjects) {
      // Only a renderer drawn entirely with shadow materials is a shadow part;
      // a shadow-proxy submesh next to colour submeshes (M_shadowproxy_static_opaque
      // on a machine LOD0) is dropped per group, keeping the colour submeshes.
      const shadowMaterials = object.kind ? [] : [...object.materials].filter(isFbxShadowName);
      const overlayMaterial = shadowMaterials.find((name) => fbxShadowKind(name) === "overlay");
      if (overlayMaterial) object.kind = "overlay";
      else if (shadowMaterials.length && shadowMaterials.length === object.materials.size) object.kind = "shadow";
      if (!object.kind && (vfxPattern.test(object.name) || [...object.materials].some((name) => vfxPattern.test(name)))) {
        object.kind = "vfx";
      }
      delete object.materials;
    }
    // A prefab whose every renderer is off (switched on by gameplay or a
    // timeline) still shows its parts; otherwise off renderers start hidden.
    const allPrefabHidden = meshObjects.every((object) => object.prefabHidden || object.kind === "shadow");
    for (const object of meshObjects) {
      if (allPrefabHidden || !object.prefabHidden) delete object.prefabHidden;
    }
    const hasPlain = meshObjects.some((object) => !object.kind && !object.prefabHidden);
    const lodLevels = [...new Set(meshObjects.map((object) => object.lod).filter((lod) => lod !== null))].sort((a, b) => a - b);
    const bestByFamily = new Map();
    for (const object of meshObjects) {
      if (object.lod === null) continue;
      bestByFamily.set(object.lodFamily, Math.min(bestByFamily.get(object.lodFamily) ?? Infinity, object.lod));
    }
    // A model made only of shadow casters still shows them for inspection.
    const onlyShadows = meshObjects.length > 0 && meshObjects.every((object) => object.kind === "shadow");
    const visibleLevels = [];
    for (const object of meshObjects) {
      object.defaultVisible = object.prefabHidden ? false
        : object.kind === "shadow" ? onlyShadows : object.kind === "vfx" ? !hasPlain : true;
      object.bestLod = object.lod === null ? null : bestByFamily.get(object.lodFamily);
      if (object.defaultVisible && object.lod !== null) visibleLevels.push(object.bestLod);
    }
    // A low-detail-only body and a multi-LOD accessory are independent parts.
    // A single global LOD number used to hide the whole body. This is a stored
    // geometry inspection preset, not a claim about the game's LOD selection.
    const mixedLods = new Set(visibleLevels).size > 1;
    const lod = mixedLods ? "best" : visibleLevels.length ? visibleLevels.reduce((a, b) => Math.min(a, b)) : lodLevels[0] ?? null;
    for (const object of meshObjects) object.framed = object.defaultVisible && (object.lod === null || object.lod === (lod === "best" ? object.bestLod : lod));

    // Group triangles by object and material name so each group is one draw
    // call that can be hidden with its object.
    const groupKey = (object, material) => `${objectIndex.get(object)}\u0000${material}`;
    const groupCounts = new Map();
    const missingUv1 = new Set();
    for (const { object, triangleSlots, materials, uv1 } of parts) {
      for (const slot of triangleSlots) {
        const key = groupKey(object, materials[slot] || "");
        if (!uv1) missingUv1.add(key);
        groupCounts.set(key, (groupCounts.get(key) || 0) + 3);
      }
    }
    const groups = [];
    const groupCursor = new Map();
    let totalIndices = 0;
    for (const [key, count] of groupCounts) {
      const split = key.indexOf("\u0000");
      const groupMaterial = key.slice(split + 1), groupObject = Number(key.slice(0, split));
      groups.push({ material: groupMaterial, object: groupObject, start: totalIndices, count,
        materialId: meshObjects[groupObject]?.materialSlots.get(groupMaterial) ?? null,
        hasUv1: !missingUv1.has(key),
        ...(!meshObjects[groupObject]?.kind && isFbxShadowName(groupMaterial)
          && fbxShadowKind(groupMaterial) === "shadow" ? { casterOnly: true } : {}) });
      groupCursor.set(key, totalIndices);
      totalIndices += count;
    }

    // HGRP/Effect/VFXDecal boxes project onto scene depth, which the viewer
    // lacks: each decal part is laid onto its own floor (object y = 0, where
    // the retail height fade is 1), keeping the top faces, with uv0 = the
    // retail obj.xz + 0.5 (FBX negates Unity x).
    const slotId = (object, name) => meshObjects[objectIndex.get(object)]?.materialSlots.get(name) ?? null;
    const partDecal = (object, materials) => Boolean(decalFor && materials.length
      && materials.every((name) => decalFor(name, slotId(object, name))));
    const positions = new Float32Array(totalVertices * 3);
    const uvs = hasUvs || parts.some((part) => partDecal(part.object, part.materials)) ? new Float32Array(totalVertices * 2) : null;
    const uvs1 = parts.some(part => part.uv1) ? new Float32Array(totalVertices * 2) : null;
    const tangents = parts.some(part => part.tangent) ? new Float32Array(totalVertices * 3) : null;
    const welds = new Uint32Array(totalVertices);
    const indices = new Uint32Array(totalIndices);
    let vertexBase = 0;
    const frameRanges = [];
    // VLB beam meshes are unit cones that the retail vertex program places,
    // and its fragment shades in that cone space. A model of nothing but
    // beams keeps cone space as its model space; a beam inside a larger
    // prefab is placed, then moved by its node like any other part.
    const partVlb = (object, materials) => {
      if (!vlbFor || !materials.length) return null;
      const vlbs = materials.map((name) => vlbFor(name, slotId(object, name)));
      return vlbs.every(Boolean) ? vlbs[0] : null;
    };
    const beamsOnly = parts.every((part) => partVlb(part.object, part.materials));
    const coneVertex = [0, 0, 0];
    for (const { object, vertices, polygonIndex, controlPoint, uv, uv1, triangles, triangleSlots, transform: partMatrix, materials, mirrored } of parts) {
      const vlb = partVlb(object, materials);
      const decal = !vlb && partDecal(object, materials);
      const m = vlb && beamsOnly ? null : partMatrix;
      if (fogFor && materials.length && materials.every((name) => fogFor(name, slotId(object, name)))) {
        meshObjects[objectIndex.get(object)].fogBox = fbxFogBox(vertices, m);
      }
      const flip = mirrored && Boolean(m);
      if (meshObjects[objectIndex.get(object)].framed) {
        frameRanges.push([vertexBase * 3, (vertexBase + polygonIndex.length) * 3]);
      }
      const firstUse = new Int32Array(Math.floor(vertices.length / 3)).fill(-1);
      for (let pv = 0; pv < polygonIndex.length; pv += 1) {
        const cp = controlPoint(pv);
        let x = vertices[cp * 3];
        let y = vertices[cp * 3 + 1];
        let z = vertices[cp * 3 + 2];
        if (vlb) {
          vlbConeVertex(vlb, x, y, z, coneVertex);
          [x, y, z] = coneVertex;
        }
        if (decal) y = 0;
        const out = (vertexBase + pv) * 3;
        if (m) {
          positions[out] = m[0] * x + m[4] * y + m[8] * z + m[12];
          positions[out + 1] = m[1] * x + m[5] * y + m[9] * z + m[13];
          positions[out + 2] = m[2] * x + m[6] * y + m[10] * z + m[14];
        } else {
          positions[out] = x;
          positions[out + 1] = y;
          positions[out + 2] = z;
        }
        if (firstUse[cp] < 0) firstUse[cp] = pv;
        welds[vertexBase + pv] = vertexBase + firstUse[cp];
        if (decal) {
          uvs[(vertexBase + pv) * 2] = 0.5 - x;
          uvs[(vertexBase + pv) * 2 + 1] = z + 0.5;
        } else if (uv) {
          const u = fbxLayerIndex(uv, pv, cp);
          uvs[(vertexBase + pv) * 2] = uv.values[u * 2] || 0;
          uvs[(vertexBase + pv) * 2 + 1] = uv.values[u * 2 + 1] || 0;
        }
        if (uv1) {
          const u = fbxLayerIndex(uv1, pv, cp);
          uvs1[(vertexBase + pv) * 2] = uv1.values[u * 2] || 0;
          uvs1[(vertexBase + pv) * 2 + 1] = uv1.values[u * 2 + 1] || 0;
        }
      }
      for (let t = 0; t < triangleSlots.length; t += 1) {
        const key = groupKey(object, materials[triangleSlots[t]] || "");
        let cursor = groupCursor.get(key);
        if (decal && [0, 1, 2].some((k) => vertices[controlPoint(triangles[t * 3 + k]) * 3 + 1] <= 0)) {
          // Only the box's top faces stay; the rest collapse to a point.
          indices.fill(vertexBase + triangles[t * 3], cursor, cursor + 3);
          cursor += 3;
          groupCursor.set(key, cursor);
          continue;
        }
        indices[cursor++] = vertexBase + triangles[t * 3];
        indices[cursor++] = vertexBase + triangles[t * 3 + (flip ? 2 : 1)];
        indices[cursor++] = vertexBase + triangles[t * 3 + (flip ? 1 : 2)];
        groupCursor.set(key, cursor);
      }
      vertexBase += polygonIndex.length;
    }
    const mesh = finalizeMesh(positions, indices, faceCount, meshObjects.length, welds, frameRanges);
    // Keep the welded geometric normal for any missing or unusable corner.
    vertexBase = 0;
    for (const { normal, tangent, frames, transform, polygonIndex, controlPoint } of parts) {
      if (normal) {
        for (let pv = 0; pv < polygonIndex.length; pv++) {
          const cp = controlPoint(pv), out = (vertexBase + pv) * 3;
          const offset = frames ? cp * 12 : 0;
          writeFbxDirection(mesh.normals, out, normal, pv, cp, frames || transform, offset, true);
          if (tangent) writeFbxDirection(tangents, out, tangent, pv, cp, frames || transform, offset, false);
        }
      }
      vertexBase += polygonIndex.length;
    }
    for (const object of meshObjects) {
      object.visible = object.defaultVisible;
      delete object.framed;
    }

    // Re-pose for animation playback: the same placement, skinning and
    // direction code as above, with clip-driven local matrices replacing the
    // rest locals of the bones a clip binds. Untouched nodes keep their rest
    // pose, so a partial clip still deforms only what it animates.
    const restLocals = new Map();
    const restLocal = (id) => {
      if (!restLocals.has(id)) restLocals.set(id, fbxModelLocalMatrix(models.get(id)).local);
      return restLocals.get(id);
    };
    const parentModel = (id) => (parentsOf.get(id) || []).find((candidate) => models.has(candidate)) || null;
    const animated = parts.some((part) => part.owner !== null);
    const rig = animated ? {
      nodes: [...models.keys()].map((id) => ({ id, name: modelName(id), parent: parentModel(id) })),
      restLocal,
      pose(locals) {
        const worlds = new Map();
        const world = (id, depth = 0) => {
          if (worlds.has(id)) return worlds.get(id);
          const local = locals.get(id) || restLocal(id);
          const parent = parentModel(id);
          const value = parent && depth < 256 ? mat4Multiply(world(parent, depth + 1), local) : local;
          worlds.set(id, value);
          return value;
        };
        const out = mesh.positions;
        let base = 0;
        for (const part of parts) {
          const count = part.polygonIndex.length;
          const vlb = partVlb(part.materials);
          if (part.owner === null || (vlb && beamsOnly)) {
            base += count;
            continue;
          }
          const meshWorld = mat4Multiply(world(part.owner), part.geometric);
          let source = part.raw, m = meshWorld, frames = null;
          if (part.clusters.length) {
            const skin = skinVertices(part.raw, part.clusters.map((cluster) => ({
              ...cluster, matrix: mat4Multiply(world(cluster.bone), cluster.bind) })),
            meshWorld, part.geometric, Boolean(part.normal));
            source = skin.posed;
            frames = skin.frames;
            m = null;
          }
          for (let pv = 0; pv < count; pv += 1) {
            const cp = part.controlPoint(pv);
            let x = source[cp * 3], y = source[cp * 3 + 1], z = source[cp * 3 + 2];
            if (vlb) {
              vlbConeVertex(vlb, x, y, z, coneVertex);
              [x, y, z] = coneVertex;
            } else if (partDecal(part.materials)) {
              y = 0;
            }
            const at = (base + pv) * 3;
            if (m) {
              out[at] = m[0] * x + m[4] * y + m[8] * z + m[12];
              out[at + 1] = m[1] * x + m[5] * y + m[9] * z + m[13];
              out[at + 2] = m[2] * x + m[6] * y + m[10] * z + m[14];
            } else {
              out[at] = x;
              out[at + 1] = y;
              out[at + 2] = z;
            }
          }
          part.posedFrames = frames;
          part.posedMatrix = m;
          base += count;
        }
        if (parts.some((part) => !part.normal)) {
          mesh.normals.set(finalizeMesh(out, mesh.indices, faceCount, meshObjects.length, welds).normals);
        }
        base = 0;
        for (const part of parts) {
          const count = part.polygonIndex.length;
          if (part.normal && part.owner !== null && !(partVlb(part.materials) && beamsOnly)) {
            const matrix = part.posedFrames || part.posedMatrix;
            for (let pv = 0; pv < count; pv += 1) {
              const cp = part.controlPoint(pv), at = (base + pv) * 3;
              const offset = part.posedFrames ? cp * 12 : 0;
              writeFbxDirection(mesh.normals, at, part.normal, pv, cp, matrix, offset, true);
              if (part.tangent && tangents) writeFbxDirection(tangents, at, part.tangent, pv, cp, matrix, offset, false);
            }
          }
          base += count;
        }
        // Posed bounds of the framed (default-visible LOD) vertices, so
        // the animation panel's Center button can find a model the clip moves.
        const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
        for (const [start, end] of frameRanges.length ? frameRanges : [[0, out.length]]) {
          for (let i = start; i < end; i += 3) for (let k = 0; k < 3; k++) {
            const v = out[i + k];
            if (v < min[k]) min[k] = v;
            if (v > max[k]) max[k] = v;
          }
        }
        mesh.posedCenter = min[0] <= max[0] ? min.map((value, k) => (value + max[k]) / 2) : null;
        mesh.poseVersion = (mesh.poseVersion || 0) + 1;
      },
    } : null;
    return Object.assign(mesh, { uvs, uvs1, tangents, groups, objects: meshObjects, lods: lodLevels, lod, mixedLods, rig });
  }

  function cleanFbxSampleName(value) {
    return String(value || "")
      .replace(/\u0000/g, " ")
      .replace(/\s+\u0001\S*$/, "")
      .replace(/^[A-Za-z]+::/, "")
      .replace(/\s+/g, " ")
      .trim();
  }

  function assetHref(relPath) {
    return exportFullHref(relPath, ASSET_STATE.sourceRoots, ASSET_STATE.exportRoot);
  }

  function countBy(arr, fn) {
    const out = {};
    for (const item of arr) {
      const key = fn(item);
      out[key] = (out[key] || 0) + 1;
    }
    return out;
  }

  // A Sprite crop has pixels but no file of its own.
  function formatAssetSize(entry) {
    if (entry?.cropOf) return entry.size > 0
      ? `${entry.pixelSize} / ${formatBytes(entry.size)}` : entry.pixelSize;
    return formatBytes(entry ? entry.size : 0);
  }

  function formatBytes(bytes) {
    const units = ["B", "KB", "MB", "GB"];
    let value = Number(bytes || 0);
    let unitIndex = 0;
    while (value >= 1024 && unitIndex < units.length - 1) {
      value /= 1024;
      unitIndex += 1;
    }
    const digits = value >= 100 || unitIndex === 0 ? 0 : value >= 10 ? 1 : 2;
    return `${value.toFixed(digits)} ${units[unitIndex]}`;
  }

  function formatDuration(seconds) {
    const total = Math.max(0, Math.round(Number(seconds) || 0));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    if (h) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
    return `${m}:${String(s).padStart(2, "0")}`;
  }

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  async function copyTextToClipboard(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (_error) {
      return false;
    }
  }

  function init() {
    ASSET_STATE.previewBackground = resolveInitialPreviewBackground();
    syncAssetControls = bindPreviewControls($("#asset-preview-bg-controls"), ASSET_STATE, queueModelRender);
    setAssetUiLocale(resolveInitialUiLocale(), { refresh: false });
    syncDebugViewVisibility();
    bindViewTabs();
    bindAssetEvents();
    window.addEventListener("webui:ui-locale-changed", (event) => {
      setAssetUiLocale(event.detail && event.detail.locale);
    });
    window.addEventListener("webui:language-changed", () => {
      if (ASSET_STATE.facets && ASSET_STATE.entries?.length) {
        ASSET_STATE.facets.invalidate().render(ASSET_STATE.entries);
        applyAssetFilters();
        if (ASSET_STATE.selected) renderAssetDetail(ASSET_STATE.selected);
      }
    });
    window.addEventListener("webui:debug-changed", syncDebugViewVisibility);
    ensureAssetPanelToggle();
    window.WebUI.locateCurrent?.bind($("#asset-locate-current"), locateSelectedAsset);
    setActiveView(resolveViewFromHash(), { updateHash: false });
    Object.assign(window.WebUI, { setViewBusy, setShellStatus, clearShellStatus, setActiveView, createModelPreviewGroup });
  }

  init();
})();
