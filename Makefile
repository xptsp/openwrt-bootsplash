include $(TOPDIR)/rules.mk

PKG_NAME:=bootsplash
PKG_VERSION:=1.0
PKG_RELEASE:=1

PKG_BUILD_DIR:=$(BUILD_DIR)/$(PKG_NAME)

include $(INCLUDE_DIR)/package.mk

define Package/bootsplash
  SECTION:=utils
  CATEGORY:=Utilities
  TITLE:=Boot Splash utility
  DEPENDS:=+coreutils-sleep
  CONFFILES:=/etc/config/bootsplash /etc/splash.raw
  PKGARCH:=all
endef

define Package/bootsplash/description
 Creates a Plymouth-style boot splash screen for OpenWRT.
endef

define Build/Prepare
	mkdir -p $(PKG_BUILD_DIR)
endef

define Build/Compile
endef

define Package/bootsplash/install
	$(INSTALL_DIR) $(1)/etc/init.d
	$(INSTALL_BIN) ./files/bootsplash.init $(1)/etc/init.d/bootsplash
	$(INSTALL_DIR) $(1)/etc/config
	$(INSTALL_CONF) ./files/bootsplash.config $(1)/etc/config/bootsplash
endef

$(eval $(call BuildPackage,bootsplash))
