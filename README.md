<p align="center"><img src="https://jiangzhiliang-ai.github.io/LayerLab/showcase/studio-icon.png" width="64" alt="LayerLab"></p>
<h1 align="center">LayerLab</h1>
<p align="center"><strong>把平面图片拆成可编辑的图层</strong></p>
<p align="center">从照片里提取商品，拖到新场景里，导出透明 PNG 或分层 PSD。<br>在无限画布上批量处理多张图片，模型在本机运行，原图无需上传。</p>
<p align="center"><a href="https://jiangzhiliang-ai.github.io/LayerLab/?v=012"><strong>在线拖动示例</strong></a>　·　<a href="https://github.com/JiangZhiliang-ai/LayerLab/releases/latest/download/LayerLab-source.zip">下载源码 ZIP</a>　·　<a href="#安装与使用">安装与使用</a>　·　<a href="LayerLab/README.md#配置精修服务">精修服务配置</a></p>

[![在内置六层示例中，把金色猫摆件从木柜拖到海岸照里](https://jiangzhiliang-ai.github.io/LayerLab/showcase/flow.gif?v=011)](https://jiangzhiliang-ai.github.io/LayerLab/?v=012#how)

**[在线切换摆件图层](https://jiangzhiliang-ai.github.io/LayerLab/?v=012#room)**　·　[下载家居六层 PSD](https://jiangzhiliang-ai.github.io/LayerLab/showcase/room.psd?v=011)

在本地工作台点左上角的画布名称，选「双图示例」。保留默认设置，点「查看示例拆分结果」，就能把金色猫摆件从木柜拖到海边，书本留在原位。

用「光影融合」添加投影后，导出的 [海岸 PSD](https://jiangzhiliang-ai.github.io/LayerLab/showcase/final.psd?v=011) 里，摆件、投影和背景可以分开调整。

| 摆件在木柜上 | 移开摆件，书本留在原位 |
| :---: | :---: |
| ![六层示例里，金色猫摆件挡住了书脊](https://jiangzhiliang-ai.github.io/LayerLab/showcase/room-study.png?v=011) | ![移开摆件后露出的三本书、画框和桌面](https://jiangzhiliang-ai.github.io/LayerLab/showcase/background.png?v=011) |

## 把照片里的物件存成透明 PNG

在「图层精修」里点选摆件，点击「单层 PNG」。保存的透明素材可以直接用在另一张海报里，原照片保持不变。

![在平面照片上点选透明素材并保存 PNG](https://jiangzhiliang-ai.github.io/LayerLab/showcase/select.gif?v=011)

想在原图上重新排版，选择「提为独立图层并补背景」。摆件可以单独移动，模型会补绘它原先挡住的区域。

<details>
<summary><strong>查看光影融合和投影效果</strong></summary>

把摆件拖到海岸照上，选中摆件，打开「图层精修 → 光影融合」，点「融合到下方图片」。投影单独占一层。

点「导出文件」，在「所在画面 · 海岸」下选「画面 PSD」，即可只保存海岸、投影和摆件。

![调色并生成投影的工作台实录](https://jiangzhiliang-ai.github.io/LayerLab/showcase/light.gif?v=011)

| 刚拖入海岸照 | 调色、加投影后 |
| :---: | :---: |
| ![未加投影的海岸照](https://jiangzhiliang-ai.github.io/LayerLab/showcase/plain.png?v=011) | ![添加投影后的合成图](https://jiangzhiliang-ai.github.io/LayerLab/showcase/final.png?v=011) |

</details>

[透明摆件 PNG](https://jiangzhiliang-ai.github.io/LayerLab/showcase/cat.png?v=011)　·　[合成图 PNG](https://jiangzhiliang-ai.github.io/LayerLab/showcase/final.png?v=011)　·　[三层 PSD](https://jiangzhiliang-ai.github.io/LayerLab/showcase/final.psd?v=011)

## 批量提取多张图里的商品

把一组照片放上画布，打开「图层精修 → 批量拆图 → 按物件提取」。点击「先识别」，勾选每张图里要保留的物件，再一起拆分。

示例 PSD 包含从两张照片中提取的四个物件，以及两张预先保存的空场景底图。打开文件，可以分别移动两组摆件和花瓶。

[![批量拆分后的两组图片，右侧列出六个图层](https://jiangzhiliang-ai.github.io/LayerLab/showcase/batch.png?v=011)](https://jiangzhiliang-ai.github.io/LayerLab/?v=012#batch)

[查看批量记录](https://jiangzhiliang-ai.github.io/LayerLab/?v=012#batch)　·　[下载原图和空场景底图](https://jiangzhiliang-ai.github.io/LayerLab/showcase/batch-inputs.zip)　·　[下载双图六层 PSD](https://jiangzhiliang-ai.github.io/LayerLab/showcase/batch.psd?v=011)

### 补全被遮挡的部分

配置 [SegRefiner 和 PCNet](LayerLab/README.md#可选权重) 后，在已拆开的图组中选中书本，点击「图层精修 → 补全被挡部分」。对比基础补全和单图深修，再打开「查看来源」。右图的橙色区域由模型推测，标色只在预览中显示。确认后只更新书本图层。

![书脊缺口的基础补全和单图深修对比](https://jiangzhiliang-ai.github.io/LayerLab/showcase/repair.png)

如果还有同一物件的另一张照片，可以用透明 PNG 或画布上的图层作参考。[查看参考图用法](LayerLab/README.md#复杂材质与隐藏细节)

## 找回素材的上一个版本

打开「素材关系」，查看摆件来自哪张图、现在用在哪张图。进入「流转记录」，选择「预览恢复 → 恢复此版本」。示例中摆件回到木柜上，海岸的关联投影也随之消失。其他素材保持原样。

![从流转记录中预览并恢复提取时的版本](https://jiangzhiliang-ai.github.io/LayerLab/showcase/journey.gif?v=011)

<details>
<summary>查看素材关系和恢复范围</summary>

![从家居照中提取摆件并用在海岸照中](https://jiangzhiliang-ai.github.io/LayerLab/showcase/relations.png?v=011)

在画布左上角打开「素材关系」，点击「流转记录」。点底部缩略图查看单件素材，或切换到「全部记录」查看本画布的操作，包括已移除的素材。复制或通过素材库带入的已有记录标为「来源」，仅在单件视图中展示。

点击「预览恢复」查看素材当时的外观、位置和尺寸，选择「恢复此版本」会还原该素材及关联投影。删除记录可恢复删除前的素材。恢复后可用 ⌘Z 撤销。旧条目和继承的来源记录若标注「仅记录」，则无法还原。版本依赖本机对应图片文件。

记录随画布保存。旧素材从首次加载时的状态开始，之前未记录的操作无法回溯。移入、移出按操作结束时素材中心下方的可见底图判断。撤销和重做会保留对应的变化记录。

</details>

## 安装与使用

[在线演示](https://jiangzhiliang-ai.github.io/LayerLab/?v=012)无需安装。要处理自己的图片，请[下载源码 ZIP](https://github.com/JiangZhiliang-ai/LayerLab/releases/latest/download/LayerLab-source.zip) 并解压，或克隆本仓库。源码包含工作台、精修服务代码和演示文件，不含模型、运行环境或个人项目。

| 你想做什么 | 需要安装什么 |
| --- | --- |
| 体验示例、按层数拆分、导出 PNG 或图层 ZIP | 主工作台 |
| 点选物件、补绘背景、导出分层 PSD | 主工作台和[本地精修服务](LayerLab/README.md#配置精修服务) |
| 按物件批量提取 | 除上述两部分外，按精修说明配置 CLIP 识别模型 |
| 补全已拆分图层中被遮挡的部分 | [SegRefiner 和 PCNet-M、PCNet-C](LayerLab/README.md#可选权重) |

### 1. 安装主工作台

准备 Git、Python 3 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)。安装器会创建独立的 Python 3.12 环境。下载模型使用 [Hugging Face CLI](https://huggingface.co/docs/huggingface_hub/guides/cli)，优先使用项目环境中的 `hf`。

主模型约需 **19.24 GB**。使用 macOS 14 或更高版本的 Apple 芯片 Mac 会安装 MLX 版本，主模型约需 **37.63 GB**。两种方案选其一，另需预留引擎、依赖、精修模型和输出空间。首次安装需要联网，模型装好后可在本机处理图片。

在解压后的项目根目录执行。macOS 和 Linux 使用以下命令。

```sh
cd app
python3 setup_studio.py
env/bin/python serve.py --port 8188
```

Windows 使用以下命令。

```powershell
cd app
python setup_studio.py
.\env\Scripts\python.exe serve.py --port 8188
```

打开 [本机工作台](http://127.0.0.1:8188/)，在空白画布上选一种示例。

- **把摆件拖到海边**　点左上角的画布名称，选「双图示例」，家居和海岸会同时出现。
- **只看家居图层**　点「体验示例」，画布上只有家居图。

两种方式都会选中家居图。保留默认参数，点「查看示例拆分结果」，即可使用预置的六个图层。换成自己的图片、修改层数或执行实时拆分时才会运行模型。

<details>
<summary>查看预置六层示例的操作</summary>

![在图层面板中分别开关摆件、花瓶和台灯](https://jiangzhiliang-ai.github.io/LayerLab/showcase/layers.gif?v=011)

</details>

### 2. 配置精修和 PSD 导出

在新的终端窗口回到项目根目录，按照[精修服务配置](LayerLab/README.md#配置精修服务)安装独立依赖和模型。主工作台使用端口 `8188`，精修服务使用 `8196`。完成两部分配置后，macOS 用户也可双击项目根目录的「打开分层工作台.command」启动两个服务。

**第一次拆自己的图**　把两张图片拖到无限画布。进入「图层精修」，点选或框选物件，检查透明预览后提取图层。切到「移动」把它拖到另一张图上。选择「导出文件」保存结果。

动图略去了部分等待时间。实际耗时和效果取决于硬件、模型、图像内容和尺寸。批量任务按队列处理。

## 功能与运行条件

| 工作环节 | 可用功能 | 依赖 |
| --- | --- | --- |
| 管理画布 | 多图并排、分组、复制画布、保存与恢复 | 主工作台 |
| 按层拆图 | 指定层数、描述目标、批量排队、预览与标准模式 | Ming，使用 MLX 或 ComfyUI |
| 按物件提取 | 点选、框选、排除、物件分离、补背景 | 本地精修服务、SAM 2.1、LaMa，自动识别另需 CLIP |
| 辅助识别 | 物件命名、前后关系、目标检测 | CLIP、Depth Anything V2、Faster R-CNN，按功能配置 |
| 局部编辑 | 修边、遮挡修复、光影调整、跨图复用 | 本地精修服务，毛发精修另需 ViTMatte |
| 保存成果 | 透明 PNG、拆层 ZIP、分组与画布 PSD | PSD 需要精修服务和 Node.js 依赖 |

按层拆图的输出尺寸由模型预设决定。导出尺寸与实际生成的图层细节是两个独立参数。遮挡区域由模型推断，建议保留原图进行对照。

## 本机统一工作台

双击项目根目录的「打开分层工作台.command」启动两个本地服务，使用 [统一工作台](http://127.0.0.1:8188/)。本机的 LayerLab 模型和依赖需已安装。

- 批量导入图片会并排摆放在无限画布上。选择「图层精修」后，在画布上点选、框选或修补。右侧缩略图可切换对象。按住空格拖动画布，点击「适应全部图片」查看全景。
- 单图拆分时，输入「拆成 3 层」「拆成三层」或「图层数量：3」，下拉框会同步更新。可指定 1 至 32 层，手动修改下拉框会同步替换描述中的目标层数。
- 每张图可以保留自己的临时选区。提取后生成独立图层并补背景，切到「移动」可拖至其他图片。已确认的图层自动保存，临时选区刷新后清除。使用 ⌘Z 撤销。
- 「历史原图」会在右侧新增图片。首次使用旧版素材可在「素材库」点「导入旧版素材库」，需在原浏览器中使用。
- 「导出文件」会显示 PNG 尺寸。PNG 按选区或画框的画布像素导出，视图缩放不影响文件尺寸。超过 4800 万像素或单边超过 32767 像素时，可确认下载缩小版，或取消后选择更小的范围。
- 「导出文件」中的 PSD 包括整张画布的隐藏层和可见层。选择画框时按其成员范围导出。单独选中一层不会限制画布 PSD 的范围。精修和 PSD 限 64 层、2400 万像素、最长边 12000 像素。旋转、缩放按当前画布像素写入。

## Run Manually

The instructions below start the main studio. Install Git, [uv](https://docs.astral.sh/uv/getting-started/installation/) and Python 3 first. Model downloads use the runtime’s `hf` command or a [Hugging Face CLI](https://huggingface.co/docs/huggingface_hub/guides/cli) on your PATH. Object extraction, inpainting and PSD export also need the [local precision service](LayerLab/README.md#配置精修服务). The models take 19.24 GB, or 37.63 GB on Apple Silicon with macOS 14 or later, plus space for the engine and Python packages.

### Install

Use `python` instead of `python3` on Windows.

```bash
cd app
python3 setup_studio.py
```

The installer clones ComfyUI v0.47.0 into `app/engine`, creates a Python 3.12 environment in `app/env` with PyTorch (the CUDA build on NVIDIA GPUs), then downloads the model weights into `app/data` and checks each against a pinned SHA-256. On Apple Silicon with macOS 14 or later it also installs the MLX engine and downloads its weights in place of the ComfyUI ones. Interrupted downloads resume when you run it again.

### Launch

On macOS or Linux:

```bash
env/bin/python serve.py --port 8188
```

On Windows:

```bash
env\Scripts\python serve.py --port 8188
```

Open http://127.0.0.1:8188 in your browser. With the ComfyUI weights (anywhere except Apple Silicon Macs on macOS 14 or later), add `--offload` to use ComfyUI's low-VRAM mode with CPU offload.

To update, run `git pull` from the repository root, then `python3 setup_studio.py` again in `app`.

## Use the studio

The workbench uses a single infinite canvas. The five steps on the left switch tools without replacing the document. Use the canvas name in the header to switch, create, rename or copy canvases. Undo, redo, commands, theme and help remain in the header. Zoom controls and fit-to-view are at the lower right. The bottom-left toolbar provides selection, pan, flip, copy and delete.

1. **导入图片** adds PNG, JPEG or WebP files to this canvas. You can also drop or paste images. **体验示例** starts with one room image. For the beach demo, click the canvas name at the top left and choose **双图示例**. Keep the default settings and click **查看示例拆分结果** to move the cat from the room to the beach.
2. **拆分图层** opens the selected image's settings. Leave the description empty for automatic splitting, or describe what you want to separate. Press Enter or use the split button. The room example uses prepared results with a blank description, six layers and 512 px. Changing these settings or choosing the live split command runs inference.
3. **编辑图层** lists objects across the canvas. Drag a row up or down to change the stacking order (top row is frontmost). Use ⌘/Ctrl-click to toggle individual rows or Shift-click to select a range. Drag any selected row to move the set in its existing stacking order. Escape cancels the drag. On touch screens, drag the dotted grip. Moving objects on the canvas preserves this order. Select a thumbnail, toggle its visibility, or choose **定位选中** to fit the selection. Click a layer count above a group for just its layers. The right panel previews the selection. Use its size and rotation fields for a single layer.
4. **图层精修** keeps the infinite canvas visible. Click objects on different images to build separate selections, then extract them directly onto the canvas.
5. **导出文件** downloads the selection as a PNG. Select one split layer to access the original PNG and its original layer ZIP. The ZIP includes hidden layers and excludes later edits.

**⌘-click** on Mac or **Ctrl-click** on Windows and Linux to add or remove individual layers, on the canvas or in the layer picker. **Shift-click** also works, and **Shift-drag** selects everything inside a box. Each selected layer gets its own outline. Drag a selected layer or the space between selected layers to move them together. Choose **Commands → Export PNG** to export the selection as one image. Type **frame** to keep the selected layers together for later. Double-click a frame name to focus it and press **Enter** to export it. Use **download original layer** for the full-size model output or **download layers** for the original ZIP.

After a split, the image shows its layer count. Point at an object to see its outline, then drag it off the image to pull it out. The layers underneath show what was hidden behind it. Hold **Option** (**Alt** on Windows and Linux) while dragging to leave the object in place and drag a copy instead. Press **⌘Z** (**Ctrl+Z**) to put a pulled object back. Drag the background to move the whole image. Click the layer count to see every cutout. Choose one to select it even when another layer covers it, then copy it or drag it out from its outline.

Select a layer to show its controls in the inspector. Drag any square corner or enter a **Width** or **Height** to resize proportionally. Use **Flip left/right** or **Flip top/bottom** to mirror the layer. Drag the round handle or enter a **Rotate** angle in degrees to turn it around its center. Hold **Shift** while rotating to snap to 15° increments, or press **Escape** to cancel a drag. **Export PNG** includes your transforms.

Drag empty space to pan, or hold **Space** and drag anywhere. A mouse wheel zooms at the pointer. Trackpad scrolling pans in both directions, and pinching zooms. **⌘+** and **⌘−** (**Ctrl++** and **Ctrl+−**) zoom in and out, **⌘0** (**Ctrl+0**) goes to 100%, **Shift+1** fits everything and **Shift+2** fits the selection. On a touchscreen, drag empty space to pan, pinch to zoom, or press and hold empty space, then drag to select.

Press **/** or **⌘K** (**Ctrl+K**), or click **Commands**, for the full command list. **New canvas**, **open canvas**, and **new canvas from selection** manage separate projects. Each canvas saves automatically in this installation. Canvas documents live in `app/data/user/canvases/`, imported images in `app/data/input/canvas-assets/`, and generated layers in `app/data/output/ming/`.

The split panel for each image remembers its prompt, layer count (1–32), and resolution (512 or 1024). For example, type “Make three layers: the lamp, the table, and the background.” The count updates as you type and you can change it beside the prompt. Shift+Enter starts a new line. The 512 setting uses less memory. A description can include a target box in normalized 0–999 `[left, top, right, bottom]` coordinates. Output sizes follow Ming’s aspect-ratio presets. The layer ZIP excludes the leading full-image composite.

With the ComfyUI engine, a third setting chooses **Exact** or **Fast**. Fast uses ComfyUI’s built-in EasyCache to reuse the model output on sampling steps where it barely changes. The layers come out close to Exact but not identical, mostly at object edges. On MLX, Exact uses 12 steps and Fast uses 8.

**Start** uses the platform default. When the ComfyUI weights are installed, **Start with CPU offload** also offers ComfyUI’s low-VRAM mode with CPU VAE decoding. **Cancel split** stops the selected job.

**Update** pulls launcher changes when an upstream Git remote exists and reinstalls the pinned runtime. **Reset runtime** removes the private engine code and Python environment. Install again to reuse the models and generated images.

## Backend

The installer fetches ComfyUI v0.47.0 into `app/engine` and installs dependencies into `app/env`. `app/models.json` pins the INT8 diffusion model, W4A8 Layer text encoder and BF16 VAE by revision and checksum. The browser and engine use the same loopback port. Model downloads are required once. Image processing then runs locally.

On supported Macs, **Update** adds the native MLX inference engine and **Start** uses it automatically. The private ComfyUI server handles the canvas, job queue, progress and exports. MLX streams the BF16 diffusion model and Q8 language model on Metal at 12 or 8 steps. Existing ComfyUI weights are retained when upgrading. Windows, Linux and older Macs use the original ComfyUI inference workflow. [MLX implementation](https://github.com/kikutadev/ming-layer-mlx/tree/77e76904a591753a3ff8ec884b3e4536d06cc5c9) · [MLX weights](https://huggingface.co/kikuta/Ming-Image-0.2-Design-Layer-MLX/tree/e54f4fdd2577c4ad52affe1e2e87e5bb7d405d2d)

## Local API

Use the URL shown by **Open Studio** as the base URL. `POST /studio/jobs` takes multipart form data and returns a job ID. Choose a source using an `image` file, an `asset` ID from `POST /studio/assets`, `example=room-study`, or `source_job` with the ID of an earlier upload. Supply `layers` (1–32), `resolution` (512 or 1024), and optionally `seed` and `speed` (`exact`, the default, or `fast`). Send free-form instructions with `prompt`, or a legacy per-layer list with `plan`. `GET /studio/jobs/{id}` returns `queued`, `running`, `done`, `error` or `interrupted`. A completed response includes an ordered `images` list and a `zip` URL. `GET /studio/health` reports the inference device, server process memory and the accepted `speeds`. MLX accepts `exact` and `fast`. The MLX worker runs in its own process, so its GPU allocation is reported as `null`.

### curl

```bash
curl -F example=room-study -F layers=6 -F resolution=512 -F seed=42 "$STUDIO_URL/studio/jobs"
curl "$STUDIO_URL/studio/jobs/$JOB_ID"
curl -o layers.zip "$STUDIO_URL/studio/jobs/$JOB_ID/layers.zip"
```

### Python

```python
import os
import time
import requests

base = os.environ["STUDIO_URL"].rstrip("/")
with open("design.png", "rb") as image:
    response = requests.post(base + "/studio/jobs", files={"image": image},
                             data={"layers": 3, "resolution": 512})
response.raise_for_status()
url = base + "/studio/jobs/" + response.json()["id"]
while True:
    response = requests.get(url)
    response.raise_for_status()
    job = response.json()
    if job["state"] == "done":
        archive = requests.get(base + job["zip"])
        archive.raise_for_status()
        with open("layers.zip", "wb") as output:
            output.write(archive.content)
        break
    if job["state"] in ("error", "interrupted"):
        raise RuntimeError(job["error"])
    time.sleep(2)
```

### Browser JavaScript

```javascript
const form = new FormData()
form.set("example", "room-study")
form.set("layers", "6")
form.set("resolution", "512")
form.set("seed", "42")
const queued = await fetch("/studio/jobs", { method: "POST", body: form })
if (!queued.ok) throw new Error(await queued.text())
const { id } = await queued.json()
const status = await fetch("/studio/jobs/" + id)
console.log(await status.json())
```

## 本地源码包

在项目根目录运行 `python3 tools/package_source.py`，同步 `publish/LayerLab/` 并生成 `publish/LayerLab-source.zip`。只检查现有目录和 ZIP 是否与源码一致时，运行 `python3 tools/package_source.py --check`。这两个命令均不会上传文件。仓库中的 `docs/` 是静态演示页。解压源码后也可以在浏览器中打开 `docs/index.html`，示例素材位于 `docs/showcase/`。

## 许可与第三方资源

项目许可见 [LICENSE](LICENSE)。界面图标许可见 [Lucide](app/web/lucide-license.txt)。

The sample image, sample plan and resolution presets come from the Ming project and its MIT license is in `app/licenses/Ming-MIT.txt`. [Ming reference implementation](https://github.com/inclusionAI/Ming-Image/tree/041945f5c36d20cbf0fc6debc0a810a747e19644)

The studio’s prepared room layers were generated with the bundled workflow. Sean Oulashin’s shoreline photograph is bundled under the Unsplash License. [Seashore during golden hour](https://unsplash.com/photos/seashore-during-golden-hour-KMn4VEeEPR8) · [Unsplash License](https://unsplash.com/license)

The computation graph adapts Kijai’s published layer workflow to the exact 0.2 weights and exports only the requested layers. [Kijai’s sample workflow](https://huggingface.co/Comfy-Org/Ming-Image/discussions/1#6ab52d3c2be0f956acc38af2) · [Comfy-Org model release](https://huggingface.co/Comfy-Org/Ming-Image/tree/82a2cc98f20a923cd9c1c154112cb5a9c9a21a66)

The locally installed engine retains its upstream GPL license. The bundled DM Sans font retains its SIL Open Font License in `app/licenses/DM-Sans-OFL.txt`. [ComfyUI release](https://github.com/Comfy-Org/ComfyUI/releases/tag/v0.47.0) · [DM Sans](https://github.com/google/fonts/tree/main/ofl/dmsans)
