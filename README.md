# 矿产资源开采审批调度服务

接收矿区登记、开采方案与安全核查请求，分配可过期的审批租约并核对回执。

运行 `make setup` 安装依赖，`make run` 启动服务。OpenAPI 规范位于 `/openapi.json`，交互式接口文档位于 `/docs`。运行 `make test` 检查服务契约。

```sh
curl http://127.0.0.1:8000/api/health
curl -X POST http://127.0.0.1:8000/api/dispatch/jobs -H 'Content-Type: application/json' -d '{"reference":"RADIO-017","message":"发送排期"}'
curl -X POST http://127.0.0.1:8000/api/dispatch/claim -H 'Content-Type: application/json' -d '{"worker":"node-01"}'
curl http://127.0.0.1:8000/api/dispatch/jobs
```

用领取响应中的 `id` 与 `token` 向 `POST /api/dispatch/jobs/{id}/ack` 发送完成回执。租约有效期为 60 秒。重复投递相同编号及内容会返回原记录，编号冲突或租约失效返回 HTTP 409。数据保存在 `backend/runtime/`。`POST /api/intake/{模块}` 按各模块的字段契约登记资料。

## 登记共同入库边界

类型化入口 `POST /api/intake/{模块}`（缺项 422、成功 201）与通用资源入口 `POST /api/{模块}`（始终 200，失败为 `ok=false`）共用 `app/registration.py` 的同一套记录处理，各自的 HTTP 状态、字段与失败结构保持不变：

- 矿区按 `矿区编号`、方案按 `方案编号` 等业务自然键在同一写事务内判重：同号同内容重投回放原登记，不再签发一份；同号不同内容返回各入口原约定的冲突错误，且失败不占用下一号。并发登记同一新矿区至多落一份记录。
- 普通台账与租约只入库各服务 `LIST_FIELDS` 声明的业务字段；矿区与租约各自的格式校验继续保留。
- `signoff` 台账记录按原登记号签收的材料：矿区撤回登记会级联失效其有效签收；开采方案“提交确认”须凭有效签收与已登记矿区回执核对，结果在 `plan_receipt` 独立留痕，重复请求不再签发。
- `recovery` 台账处理旧部署已存在但缺少接收记录的矿区：凭可核验原始输入与登记号补回来源；证据不足时单独挂起“待取证”，不认定为新建，补证后可再次核验。
