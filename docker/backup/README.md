

## 生成线上参数和工作流

cp params.example.yaml params.prod.yaml

python3 render.py --params params.prod.yaml --out workflow/aaa-lark-bot.prod.yml


## 部署工作流


```
1.集成->触发器->安装'lark'（langgenius/lark_trigger）
2.集成->触发器->安装'Lark 消息和群组' (langgenius/lark_message_and_group)
    a.获取群组消息需要lark开通im:message.group_msg
    b.dify的凭证出也需要添加 im:message.group_msg 
3.集成->安装->本地集成包->verycloud-veryops-0.0.1.difypkg
4.集成->工具-Swagger API作为工具->verycloud-kb.openapi.json
5.集成->模型供应商->anthropic
6.集成->工具->工具插件->在Maketplace中搜索并安装redis，并配置凭证
    a.服务器地址：redis
    b.端口：6379
    c.密码：difyai123456
    d.DB: 2
7.工作室->创建->导入应用 -> aaa-lark-bot.yml
    a.工作流中’检索 VeryCloud 知识库‘节点需要删除重新添加
        i.'query' 变量选择 text
    b.工作流中’整理知识库检索结果‘ 输入变量需要修改
        i.kb_json: 检索 VeryCloud 知识库/{x}/json Array[Object]
        ii.kb_text: 检索 VeryCloud 知识库/{x}/text String
        iii.error_message: 检索 VeryCloud 知识库/{x}/error_message String
```