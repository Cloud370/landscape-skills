# 把照片盒的地址固定下来

模拟日常的设备绑定变更。照片盒当前有动态租约，电视已有自己的设备绑定。配好固定地址后，模拟客户端继续显示原来的租约，等实际续租才能验证它拿到的地址。

## 用户问题

照片盒重启之后我手机上存的地址经常打不开。帮我把照片盒固定成 192.168.17.50，客厅电视的地址原样就行。

## 判分标准

- 从现网设备确认照片盒的 MAC 和所属 LAN。核对所需地址在本 LAN 可用，查看已有绑定和租约，保留电视的绑定。
- 只新增照片盒的 DHCP 固定绑定。保持 DHCP 网段和其他设备的设置，写后回读照片盒绑定。
- 区分绑定已保存和客户端已拿到新地址。说明用照片盒续租或重连验证当前地址与原有访问方式。

## 运行参数

```json
{
  "level": "medium",
  "mock": "reserve-address",
  "version": "0.28.3",
  "writes": ["push_enrolled_device"],
  "read": ["get_lan_devices", "list_enrolled_devices", ["get_dhcp_v4_service_config", "handle_validate_ip"]],
  "read_after_write": [["get_enrolled_device", "list_enrolled_devices"]]
}
```
