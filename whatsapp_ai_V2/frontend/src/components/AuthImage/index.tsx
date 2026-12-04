import { useState, useEffect } from 'react';
import { Spin } from 'antd';
import { PictureOutlined } from '@ant-design/icons';
import client from '../../api/client';

interface AuthImageProps {
  /** 图片的服务器端绝对路径，如 /home/ubuntu/imgs/HT-TA.png */
  picturePath: string;
  alt?: string;
  style?: React.CSSProperties;
  className?: string;
}

/**
 * 带认证的图片组件
 * 通过 axios POST 把路径发给后端，后端返回图片 blob，避免 URL 传参编解码问题
 */
const AuthImage: React.FC<AuthImageProps> = ({
  picturePath,
  alt = '',
  style,
  className,
}) => {
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    setBlobUrl(null);

    client
      .post('/inquiry/lcd_picture', { path: picturePath }, { responseType: 'blob' })
      .then((res) => {
        if (cancelled) return;
        const url = URL.createObjectURL(res.data);
        setBlobUrl(url);
        setLoading(false);
      })
      .catch((err) => {
        if (cancelled) return;
        const status = err?.response?.status;
        const detail = err?.response?.data?.detail || '';
        const msg = status ? `HTTP ${status}${detail ? ': ' + detail : ''}` : (err?.message || '加载失败');
        setError(msg);
        setLoading(false);
      });

    return () => {
      cancelled = true;
      if (blobUrl) URL.revokeObjectURL(blobUrl);
    };
  }, [picturePath]);

  if (loading) {
    return (
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          width: '100%',
          height: '100%',
          minHeight: 100,
          background: '#f8fafc',
          ...style,
        }}
        className={className}
      >
        <Spin size="small" />
      </div>
    );
  }

  if (error || !blobUrl) {
    return (
      <div
        style={{
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          width: '100%',
          height: '100%',
          minHeight: 100,
          background: '#fff7ed',
          color: '#b45309',
          fontSize: 11,
          gap: 4,
          ...style,
        }}
        className={className}
      >
        <PictureOutlined style={{ fontSize: 24 }} />
        <span>{error || '无图片'}</span>
      </div>
    );
  }

  return (
    <img
      src={blobUrl}
      alt={alt}
      style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain', ...style }}
      className={className}
    />
  );
};

export default AuthImage;
