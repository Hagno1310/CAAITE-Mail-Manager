# Hàng đợi gửi mail nằm trong Postgres, worker chạy chung process với FastAPI

Với quy mô ~2000 mail/đợt, giới hạn 10 mail/giây và mỗi lúc chỉ một đợt gửi, Redis/Celery là thừa. Hàng đợi chính là bảng `campaign_recipients` (lấy việc bằng `FOR UPDATE SKIP LOCKED`), worker là một vòng lặp asyncio khởi động trong `lifespan` của app. Ràng buộc kéo theo: chỉ chạy **1 process uvicorn**, vì chạy nhiều process sẽ có nhiều worker. Khi cần gửi song song nhiều đợt hoặc scale ngang thì tách worker ra process riêng (vẫn dùng cùng bảng).
