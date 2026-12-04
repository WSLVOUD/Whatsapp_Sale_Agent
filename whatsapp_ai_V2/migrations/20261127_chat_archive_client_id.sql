-- Phase 35：给聊天归档加「发送方稳定身份」。
-- 目的：同一条消息可能被三条推送路径各画一次（notify_sent 无 id / UltraMsg 回显 / cursor 拉取），
-- 前端原来只能靠「同内容 + 时间窗」猜，会误合并也会漏合并。有了 client_id，前端可以精确 upsert。
ALTER TABLE chat_history_archive
  ADD COLUMN client_id VARCHAR(64) NULL AFTER msgid,
  ADD INDEX idx_archive_client_id (client_id);
