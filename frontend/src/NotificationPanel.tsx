import { useCallback, useEffect, useState } from "react";
import { apiRequest, type NotificationList } from "./api";

function NotificationPanel({ token }: { token: string }) {
  const [isOpen, setIsOpen] = useState(false);
  const [notifications, setNotifications] = useState<NotificationList>({
    unread_count: 0,
    items: [],
  });
  const [error, setError] = useState("");

  const loadNotifications = useCallback(async () => {
    try {
      const result = await apiRequest<NotificationList>(
        token,
        "/api/notifications?limit=50",
      );
      if (result) {
        setNotifications(result);
        setError("");
      }
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "Unable to load notifications",
      );
    }
  }, [token]);

  useEffect(() => {
    void loadNotifications();
    const timer = window.setInterval(() => void loadNotifications(), 30_000);
    return () => window.clearInterval(timer);
  }, [loadNotifications]);

  const markRead = async (id: string) => {
    try {
      await apiRequest(token, `/api/notifications/${id}/read`, { method: "POST" });
      await loadNotifications();
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "Unable to mark notification as read",
      );
    }
  };

  const markAllRead = async () => {
    try {
      await apiRequest(token, "/api/notifications/read-all", { method: "POST" });
      await loadNotifications();
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "Unable to mark notifications as read",
      );
    }
  };

  return (
    <div className="notification-control">
      <button
        className="icon-button notification-button"
        type="button"
        aria-label={`Notifications${notifications.unread_count ? `, ${notifications.unread_count} unread` : ""}`}
        aria-expanded={isOpen}
        onClick={() => {
          setIsOpen((open) => !open);
          if (!isOpen) void loadNotifications();
        }}
      >
        ♧
        {notifications.unread_count > 0 && (
          <span className="notification-count">
            {notifications.unread_count > 99 ? "99+" : notifications.unread_count}
          </span>
        )}
      </button>
      {isOpen && (
        <section className="notification-panel" aria-label="Notifications">
          <header className="notification-panel-header">
            <div>
              <strong>Notifications</strong>
              <span>{notifications.unread_count} unread</span>
            </div>
            <button
              className="inline-action"
              type="button"
              onClick={() => void markAllRead()}
              disabled={notifications.unread_count === 0}
            >
              Mark all read
            </button>
          </header>
          {error && <div className="notification-error" role="alert">{error}</div>}
          <div className="notification-list">
            {notifications.items.length === 0 ? (
              <div className="management-empty">You’re all caught up.</div>
            ) : notifications.items.map((item) => (
              <article
                className={`notification-item${item.read_at ? "" : " unread"}`}
                key={item.id}
              >
                <div>
                  <strong>{item.title}</strong>
                  <p>{item.message}</p>
                  <time dateTime={item.created_at}>
                    {new Date(item.created_at).toLocaleString()}
                  </time>
                </div>
                {!item.read_at && (
                  <button
                    className="inline-action"
                    type="button"
                    onClick={() => void markRead(item.id)}
                  >
                    Mark read
                  </button>
                )}
              </article>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

export default NotificationPanel;
